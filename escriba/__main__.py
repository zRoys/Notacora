"""Lanzador de Notacora.

  python -m escriba analyze     Analiza el equipo y muestra el perfil recomendado
  python -m escriba setup       Analiza, instala lo necesario y deja Notacora funcionando
  python -m escriba run         Inicia la app residente (lo usa el arranque automático)
  python -m escriba test        Diagnóstico rápido de audio, detección y modelos
  python -m escriba acceso      Crea el acceso directo en el menú Inicio / de aplicaciones
  python -m escriba salir       Cierra la app, salvo que esté grabando o creando una nota
  python -m escriba uninstall   Quita el arranque automático (y opcionalmente los datos)
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import config
from .config import DATA_DIR, IS_LINUX, IS_MAC, IS_WIN

ROOT_DIR = Path(__file__).resolve().parents[1]


# --------------------------------------------------------------- consola ---
def say(msg: str = "") -> None:
    print(msg, flush=True)


def step(n: int, total: int, msg: str) -> None:
    say(f"\n[{n}/{total}] {msg}")


def ask(question: str, default: bool, assume_yes: bool) -> bool:
    if assume_yes:
        return default
    hint = "[S/n]" if default else "[s/N]"
    ans = input(f"{question} {hint} ").strip().lower()
    return default if not ans else ans in ("s", "si", "sí", "y", "yes")


def ask_text(question: str, default: str, assume_yes: bool) -> str:
    if assume_yes:
        return default
    ans = input(f"{question} [{default}] ").strip()
    return ans or default


def bar(done: float, total: float, width: int = 30) -> str:
    frac = 0 if not total else min(1.0, done / total)
    return f"[{'#' * int(frac * width)}{'.' * (width - int(frac * width))}] {frac * 100:5.1f}%"


def pip_install(*args: str) -> None:
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--disable-pip-version-check", *args], check=True)


# --------------------------------------------------------------- analyze ---
def print_report(hw, prof) -> None:
    from .profiles import estimate_minutes

    say("Equipo detectado")
    say(f"  Sistema : {hw.os} {hw.os_version} ({hw.arch}){'  [WSL]' if hw.is_wsl else ''}")
    say(f"  CPU     : {hw.cpu_name}")
    say(f"            {hw.physical_cores} núcleos / {hw.logical_cores} hilos · AVX2: {_yn(hw.avx2)} · AVX-512: {_yn(hw.avx512)}")
    say(f"  RAM     : {hw.ram_gb} GB (libre ahora: {hw.ram_available_gb} GB)")
    for g in hw.gpus or []:
        extra = f" · {g.vram_gb} GB VRAM" if g.vram_gb else ""
        kind = "integrada" if g.integrated else "dedicada"
        say(f"  GPU     : {g.name} ({kind}{extra})")
    if not hw.gpus:
        say("  GPU     : ninguna detectada")
    say(f"  Disco   : {hw.disk_free_gb} GB libres")
    say("")
    say(f"Perfil recomendado: {prof.name} — {prof.label}")
    for r in prof.reasons:
        say(f"  · {r}")
    say(f"  Transcripción : Whisper {prof.whisper['model']} en {prof.whisper['device'].upper()} ({prof.whisper['compute_type']})")
    say(f"  Notas (LLM)   : {prof.llm_model}" + (f"  (respaldo: {prof.fallback_model})" if prof.fallback_model else ""))
    say(f"  Descarga aprox.: {prof.download_gb:.1f} GB")
    est = estimate_minutes(prof, 60)
    say(f"  Tiempo estimado para procesar 1 h de reunión: ~{est:.0f} min")


def _yn(v) -> str:
    return "sí" if v else ("no" if v is False else "?")


def cmd_analyze(args) -> int:
    from .hardware import analyze
    from .profiles import choose

    hw = analyze()
    print_report(hw, choose(hw, args.profile, cpu_only=args.cpu_only))
    return 0


# ----------------------------------------------------------------- setup ---
def _platform_guard(hw) -> bool:
    if IS_MAC:
        say("macOS aún no está soportado: no hay forma estándar de grabar el audio del sistema")
        say("ni de saber qué app usa el micrófono. Windows y Linux sí lo están.")
        return False
    if hw.is_wsl:
        say("Estás dentro de WSL: desde aquí no se puede grabar el audio de Windows.")
        say("Ejecuta el instalador desde Windows (PowerShell): .\\install.ps1")
        return False
    return True


def _setup_ollama(cfg: dict, prof, hw, assume_yes: bool) -> dict:
    from . import ollama_install as oi
    from .llm import Ollama, find_binary

    lcfg = dict(cfg["llm"])
    if oi.is_installed():
        say(f"  Usando el Ollama portátil de Notacora ({oi.OLLAMA_DIR})")
        return {**lcfg, "mode": "portable", "url": oi.PORTABLE_URL, "binary": str(oi.binary_path()),
                "models_dir": str(oi.OLLAMA_MODELS_DIR)}
    system = find_binary({})
    if system:
        say(f"  Ollama ya instalado en el sistema: {system} (se reutiliza)")
        return {**lcfg, "mode": "native", "url": "http://127.0.0.1:11434", "binary": system, "models_dir": ""}
    if IS_WIN and Ollama({"url": "http://127.0.0.1:11434"}).is_up():
        say("  Hay un servidor Ollama corriendo en este equipo (se reutiliza)")
        return {**lcfg, "mode": "native", "url": "http://127.0.0.1:11434", "binary": "", "models_dir": ""}
    say("  No hay Ollama. Notacora instalará una copia portátil en su carpeta de datos:")
    say("  sin instalador, sin permisos de administrador y sin servicio en segundo plano.")
    if not ask("  ¿Descargar Ollama ahora?", True, assume_yes):
        say("  Sin LLM: las notas tendrán transcripción pero no resumen.")
        return {**lcfg, "mode": "none"}
    keep_gpu = bool(hw.best_nvidia) or any(g.vendor == "amd" and not g.integrated for g in hw.gpus)
    last = [0.0]

    def progress(done, total):
        if time.time() - last[0] > 0.5 or done == total:
            last[0] = time.time()
            print(f"\r  {bar(done, total)} {done / 1e6:7.0f} MB", end="", flush=True)

    oi.install(keep_gpu_libs=keep_gpu, progress=progress, log=lambda m: say(f"\n  {m}"))
    return {**lcfg, "mode": "portable", "url": oi.PORTABLE_URL, "binary": str(oi.binary_path()),
            "models_dir": str(oi.OLLAMA_MODELS_DIR)}


def _pull_models(lcfg: dict, models: list[str]) -> None:
    from .llm import Ollama

    with Ollama(lcfg) as server:
        for m in models:
            if server.has_model(m):
                say(f"  {m}: ya descargado")
                continue
            say(f"  Descargando {m}…")
            last = [0.0]

            def progress(ev):
                total, done = ev.get("total"), ev.get("completed")
                if total and done and (time.time() - last[0] > 0.5 or done == total):
                    last[0] = time.time()
                    print(f"\r  {bar(done, total)} {done / 1e9:5.2f}/{total / 1e9:.2f} GB", end="", flush=True)

            server.pull(m, progress)
            say("")


def _download_whisper(wcfg: dict) -> None:
    from .transcribe import LIGHTER, load_model

    models = [wcfg["model"]]
    if wcfg["device"] == "cpu" and wcfg["model"] in LIGHTER:  # por si al transcribir resulta demasiado lento
        models.append(LIGHTER[wcfg["model"]])
    for name in models:
        say(f"  Whisper {name} ({wcfg['device']})…")
        load_model({**wcfg, "model": name})


def cmd_setup(args) -> int:
    from . import autostart
    from .hardware import analyze
    from .profiles import choose, step_down

    total = 7 if args.benchmark else 6
    say("Notacora · notas de reuniones 100 % locales\n")
    step(1, total, "Analizando el equipo…")
    hw = analyze()
    if not _platform_guard(hw):
        return 1
    prof = choose(hw, args.profile, cpu_only=args.cpu_only)
    print_report(hw, prof)
    if hw.disk_free_gb < prof.download_gb + 2:
        say(f"\nEspacio insuficiente: se necesitan ~{prof.download_gb + 2:.0f} GB libres.")
        return 1
    if not ask("\n¿Instalar con este perfil?", True, args.yes):
        say("Puedes elegir otro: python -m escriba setup --profile <nombre>  (ver: python -m escriba analyze)")
        return 1

    cfg = config.load()
    step(2, total, "Preferencias")
    cfg["user_name"] = ask_text("  Tu nombre (aparece en las notas en lugar de \"Yo\", opcional):", cfg.get("user_name") or "", args.yes)
    if config.is_cloud_path(cfg["notes_dir"]):
        say(f"  La carpeta {cfg['notes_dir']} se sincroniza con la nube.")
        cfg["notes_dir"] = str(config.default_notes_dir())
        say("  Se propone una que solo está en este equipo (las notas existentes no se mueven).")
    cfg["notes_dir"] = ask_text("  Carpeta para las notas:", cfg["notes_dir"], args.yes)
    if config.is_cloud_path(cfg["notes_dir"]):
        say("  Aviso: esa carpeta se sincroniza con la nube; las notas saldrán de este equipo.")
    say("  Modo automático: graba solo al detectar una reunión. Modo manual: no vigila")
    say("  nada y graba cuando pulsas «Grabar». Se puede cambiar luego en Ajustes.")
    cfg["auto_detect"] = ask("  ¿Detectar las reuniones automáticamente?", cfg.get("auto_detect", True), args.yes)
    if IS_LINUX:
        say("  En Linux Teams suele usarse desde el navegador.")
        cfg["detect_browsers"] = ask("  ¿Grabar también cuando el navegador use el micrófono (Meet/Teams web)?", True, args.yes)
    config.ensure_dirs(cfg)

    step(3, total, "Dependencias de Python")
    if prof.whisper["device"] == "cuda":
        say("  GPU NVIDIA: instalando librerías CUDA para Whisper (~1 GB)…")
        pip_install("-r", str(ROOT_DIR / "requirements-cuda.txt"))
    else:
        say("  Sin GPU NVIDIA: no hace falta CUDA (ahorras ~1 GB)")

    step(4, total, "Motor del LLM (Ollama)")
    cfg["llm"] = _setup_ollama(cfg, prof, hw, args.yes)
    cfg["llm"]["options"] = {"num_gpu": 0} if args.cpu_only else {}

    step(5, total, "Descargando modelos")
    cfg["whisper"] = {**cfg["whisper"], **prof.whisper}
    _download_whisper(cfg["whisper"])
    if cfg["llm"]["mode"] != "none":
        _pull_models(cfg["llm"], [prof.llm_model] + ([prof.fallback_model] if prof.fallback_model else []))

    # Los modelos se asignan por las especificaciones del equipo; medir es opcional (--benchmark).
    res = None
    if args.benchmark:
        from . import benchmark

        step(6, total, "Midiendo la velocidad real de este equipo…")
    for _ in range(3 if args.benchmark else 0):
        res = benchmark.run(cfg, prof)
        say(f"  Whisper: {res['whisper_rtf']:.2f}× tiempo real · LLM: {res['prompt_tps']:.0f} tok/s lectura, "
            f"{res['gen_tps']:.1f} tok/s escritura")
        say(f"  → 1 h de reunión tardaría ~{res['minutes_per_hour']:.0f} min en procesarse")
        lighter = step_down(prof, hw)
        if res["minutes_per_hour"] <= args.max_minutes or lighter is None or args.profile:
            break
        say(f"  Es más lento de lo ideal (> {args.max_minutes} min). Probando el perfil más ligero «{lighter.name}»…")
        prof = lighter
        cfg["whisper"] = {**cfg["whisper"], **prof.whisper}
        _download_whisper(cfg["whisper"])
        if cfg["llm"]["mode"] != "none":
            _pull_models(cfg["llm"], [prof.llm_model] + ([prof.fallback_model] if prof.fallback_model else []))
    recommended = {"model": prof.llm_model, "fallback_model": prof.fallback_model, "num_ctx": prof.num_ctx}
    if cfg["llm"].get("custom"):  # modelo elegido en Ajustes: repetir la instalación no lo cambia
        recommended.pop("model")
    cfg["llm"].update(recommended)
    cfg["profile"] = {"name": prof.name, "benchmark": res, "hardware": hw.to_dict()}
    config.save(cfg)
    say(f"  Configuración guardada en {config.CONFIG_PATH}")

    step(total, total, "Arranque automático")
    if ask("  ¿Iniciar Notacora automáticamente al encender el equipo?", True, args.yes):
        say(f"  Listo: {autostart.enable()}")
    try:
        autostart.add_to_menu()
        say("  Acceso directo «Notacora» añadido al menú " + ("Inicio." if IS_WIN else "de aplicaciones."))
    except Exception as e:  # noqa: BLE001  (no impide usar la app)
        say(f"  No se pudo crear el acceso directo: {e}")
    autostart.start_background()
    if cfg["auto_detect"]:
        say("\nNotacora está corriendo. Entra a una reunión de Teams/Zoom y aparecerá la píldora de grabación.")
    else:
        say("\nNotacora está corriendo en modo manual. Pulsa «Grabar» en su ventana o en el icono junto al reloj.")
    say(f"Notas: {cfg['notes_dir']}\nLog:   {config.LOG_PATH}")
    return 0


# ------------------------------------------------------------- otros cmd ---
def cmd_run(args) -> int:
    from .app import main

    main(show_window=not args.background)
    return 0


def cmd_test(args) -> int:
    from .detect import apps_using_mic, meeting_app

    cfg = config.load()
    ok = True
    say(f"Notas: {cfg['notes_dir']}" + ("  (AVISO: se sincroniza con la nube)" if config.is_cloud_path(cfg["notes_dir"]) else "  (solo en este equipo)"))
    say("Audio")
    try:
        import soundcard as sc

        say(f"  Micrófono : {sc.default_microphone().name}")
        say(f"  Salida    : {sc.default_speaker().name}")
    except Exception as e:  # noqa: BLE001
        ok = False
        say(f"  FALLO: {e}")
    say("Detección" + ("" if cfg.get("auto_detect", True) else "  (modo manual: desactivada, se graba con el botón)"))
    say(f"  Usan el micrófono ahora: {apps_using_mic() or 'ninguna'}")
    say(f"  Reunión detectada      : {meeting_app(cfg) or 'no'}")
    say("Modelos")
    say(f"  Whisper: {cfg['whisper']['model']} ({cfg['whisper']['device']}) · LLM: {cfg['llm']['model']} ({cfg['llm']['mode']})")
    if cfg["cloud"]["provider"]:
        from .model_dialog import describe

        say(f"  Los resúmenes se escriben por internet: {describe(cfg)} (el texto sale de este equipo)")
    if cfg["llm"]["mode"] != "none":
        from .llm import Ollama

        try:
            with Ollama(cfg["llm"]) as s:
                say(f"  Ollama responde: {'sí' if s.is_up() else 'no'} · modelo descargado: {'sí' if s.has_model(cfg['llm']['model']) else 'NO'}")
        except Exception as e:  # noqa: BLE001
            ok = False
            say(f"  Ollama FALLO: {e}")
    return 0 if ok else 1


def cmd_uninstall(args) -> int:
    from . import autostart

    autostart.remove_from_menu()
    say("Arranque automático quitado." if autostart.disable() else "No había arranque automático.")
    if ask(f"¿Borrar también modelos, Ollama portátil y configuración ({DATA_DIR})? Las notas NO se borran.", False, args.yes):
        shutil.rmtree(DATA_DIR, ignore_errors=True)
        say("Datos borrados.")
    say("Si Notacora está corriendo, ciérrala con: python -m escriba salir")
    return 0


def cmd_shortcut(args) -> int:
    from . import autostart

    say(f"Acceso directo creado: {autostart.add_to_menu()}")
    return 0


def cmd_quit(args) -> int:
    from .app import ask_to_quit

    if ask_to_quit():
        say("Notacora está cerrada.")
        return 0
    say("Notacora sigue abierta: está grabando o creando una nota.")
    return 1


def cmd_mode(args) -> int:
    cfg = config.load()
    if args.mode:
        cfg["auto_detect"] = args.mode == "auto"
        config.save(cfg)  # si Notacora está corriendo, aplica el cambio en ~1 s
    auto = cfg.get("auto_detect", True)
    say(f"Modo: {'automático' if auto else 'manual'} — " +
        ("graba solo al detectar una reunión." if auto else
         "no vigila el micrófono; graba solo cuando pulsas «Grabar»."))
    if not args.mode:
        say("Cambiar: python -m escriba modo auto | manual   (o en Ajustes)")
    return 0


def _utf8_output() -> None:
    """En Windows, con la salida redirigida (archivo, CI) Python usa cp1252 y falla con "→", "·"…"""
    for stream in (sys.stdout, sys.stderr):
        enc = (getattr(stream, "encoding", "") or "").lower().replace("-", "")
        if enc != "utf8" and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def main() -> int:
    _utf8_output()
    p = argparse.ArgumentParser(prog="escriba", description="Notas de reuniones 100 % locales")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, fn in (("analyze", cmd_analyze), ("setup", cmd_setup), ("run", cmd_run),
                     ("test", cmd_test), ("uninstall", cmd_uninstall), ("modo", cmd_mode),
                     ("acceso", cmd_shortcut), ("salir", cmd_quit)):
        sp = sub.add_parser(name)
        sp.set_defaults(fn=fn)
        if name in ("analyze", "setup"):
            sp.add_argument("--profile", help="forzar un perfil (ver `analyze`)")
            sp.add_argument("--cpu-only", action="store_true", help="no usar la GPU aunque exista")
        if name in ("setup", "uninstall"):
            sp.add_argument("-y", "--yes", action="store_true", help="aceptar las opciones por defecto")
        if name == "run":
            sp.add_argument("--background", action="store_true", help="sin abrir la ventana (arranque automático)")
        if name == "modo":
            sp.add_argument("mode", nargs="?", choices=["auto", "manual"],
                            help="auto = detectar reuniones; manual = solo con el botón Grabar")
        if name == "setup":
            sp.add_argument("--benchmark", action="store_true",
                            help="medir la velocidad real y bajar de perfil si el equipo resulta lento")
            sp.add_argument("--max-minutes", type=float, default=30,
                            help="con --benchmark: si 1 h de reunión tardaría más que esto, baja a un perfil más ligero")
    args = p.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())

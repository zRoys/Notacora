"""Procesa una reunión grabada y termina (así el sistema recupera toda la memoria).

Uso: python -m escriba.worker <carpeta_de_sesion>
     python -m escriba.worker --redo <nota> <plantilla>   (rehace el resumen de una nota guardada)
Escribe en stdout líneas JSON: {"progress": ...} y al final {"ok": ...}.
"""
from __future__ import annotations

import datetime as dt
import gc
import json
import shutil
import sys
import threading
import time
from pathlib import Path

import psutil

from . import config, keys, library, llm, notes, sessions, templates
from .cloud import NUM_CTX, SMALL_CTX, Cloud, CloudError
from .config import DATA_DIR, IS_WIN, get_logger
from .profiles import LLM_RAM_GB, WHISPER_RAM_GB
from .transcribe import drop_echo, transcribe

log = get_logger("worker")


def emit(**msg) -> None:
    print(json.dumps(msg, ensure_ascii=False), flush=True)


def _lower_priority(proc: psutil.Process) -> None:
    low = psutil.BELOW_NORMAL_PRIORITY_CLASS if IS_WIN else 10
    try:
        if proc.nice() != low:
            proc.nice(low)
    except psutil.Error:
        pass


def yield_cpu() -> None:
    """Que el equipo siga respondiendo mientras se procesa. Ollama sube la prioridad de su modelo: se vigila."""
    me = psutil.Process()
    _lower_priority(me)

    def watch():
        while True:
            try:
                for child in me.children(recursive=True):
                    _lower_priority(child)
            except psutil.Error:
                pass
            time.sleep(1)

    threading.Thread(target=watch, daemon=True).start()


def free_gb() -> float:
    return psutil.virtual_memory().available / 1024**3


def wait_for_memory(need_gb: float, minutes: float = 5) -> bool:
    """Espera a que haya memoria libre. Pasado el tiempo se intenta igualmente; el audio ya está guardado."""
    deadline = time.monotonic() + minutes * 60
    while free_gb() < need_gb:
        if time.monotonic() >= deadline:
            log.warning("Sigue habiendo poca memoria: %.1f GB libres, harían falta %.1f", free_gb(), need_gb)
            return False
        emit(progress="memory")
        time.sleep(3)
    return True


def models_that_fit(models: list[str], measured: dict | None = None) -> list[str]:
    """Quita los modelos que no caben ahora; el último queda siempre."""
    need = {**(measured or {}), **LLM_RAM_GB}
    first = need.get(models[0], 99)  # un respaldo igual o más pesado que el elegido no sirve de nada
    models = models[:1] + [m for m in models[1:] if need.get(m, 0) < first]
    for i, model in enumerate(models[:-1]):
        if free_gb() >= need.get(model, 0):
            return models[i:]
        log.warning("%.1f GB libres no bastan para %s: se usa uno más ligero", free_gb(), model)
    wait_for_memory(need.get(models[-1], 0))
    return models[-1:]


def _is_memory_error(e: Exception) -> bool:
    text = str(e)
    if hasattr(e, "read"):
        try:
            text += e.read().decode("utf-8", "ignore")
        except Exception:  # noqa: BLE001
            pass
    return "memory" in text.lower()


def has_llm(cfg: dict) -> bool:
    return bool(cfg["cloud"]["provider"]) or cfg["llm"].get("mode") != "none"


def _make_notes(client, num_ctx: int, cfg: dict, lines: list[str], lang: str, meta: dict) -> tuple[dict, dict]:
    start = dt.datetime.fromisoformat(meta["start"])
    return llm.make_notes(client, lines, lang, cfg.get("user_name", ""), f"{start:%Y-%m-%d %H:%M}",
                          meta["duration"], num_ctx, template=templates.get(meta.get("template")),
                          user_notes=meta.get("user_notes", ""),
                          progress=lambda i, n: emit(progress="notes", part=i, parts=n))


def write_notes(cfg: dict, lines: list[str], lang: str, meta: dict) -> tuple[dict, dict]:
    """El modelo elegido; si es por internet y falla, el de este equipo. Las métricas llevan "warning" para avisar."""
    ccfg = cfg["cloud"]
    if not ccfg["provider"]:
        return _write_local(cfg, lines, lang, meta)
    try:
        client = Cloud(ccfg, keys.get(ccfg["provider"]))
        num_ctx = SMALL_CTX if ccfg["provider"] == "custom" else NUM_CTX
        try:
            data, metrics = _make_notes(client, num_ctx, cfg, lines, lang, meta)
        except CloudError as e:
            if not e.rejected or num_ctx == SMALL_CTX:
                raise
            log.info("Se reintenta por partes más pequeñas")
            data, metrics = _make_notes(client, SMALL_CTX, cfg, lines, lang, meta)
        if llm.has_content(data):
            return data, {**metrics, "model": ccfg["model"], "provider": ccfg["provider"]}
        warning = f"«{ccfg['model']}» no devolvió un resumen"
    except CloudError as e:
        warning = str(e)
    except Exception:  # noqa: BLE001
        log.exception("Falló el modelo por internet")
        warning = "Falló el modelo por internet"
    log.warning("%s; se usa el modelo de este equipo", warning)
    data, metrics = _write_local(cfg, lines, lang, meta)
    if llm.has_content(data):
        warning += ". El resumen se hizo con el modelo de tu equipo"
    return data, {**metrics, "warning": warning}


def _write_local(cfg: dict, lines: list[str], lang: str, meta: dict) -> tuple[dict, dict]:
    lcfg = cfg["llm"]
    if lcfg.get("mode") == "none":
        return llm.empty_notes(), {}
    models = [lcfg["model"]] + ([lcfg["fallback_model"]] if lcfg.get("fallback_model") else [])
    if cfg["whisper"]["device"] == "cpu":  # con GPU el modelo va en su propia memoria
        models = models_that_fit(models, lcfg.get("ram"))
    server = llm.Ollama(lcfg)
    try:
        server.start()
        for i, model in enumerate(models):
            try:
                client = llm.Ollama({**lcfg, "model": model})
                result = _make_notes(client, int(lcfg["num_ctx"]), cfg, lines, lang, meta)
                result[1]["model"] = model
                return result
            except Exception as e:  # noqa: BLE001
                if i + 1 < len(models) and _is_memory_error(e):
                    log.warning("Sin memoria para %s; usando el modelo de respaldo %s", model, models[i + 1])
                    continue
                raise
    except Exception:  # noqa: BLE001  la transcripción se guarda aunque falle el LLM
        log.exception("No se pudieron generar las notas; se guarda solo la transcripción")
    finally:
        server.stop()
    return llm.empty_notes(), {}


def _finish(session: Path, cfg: dict) -> None:
    """Marca la sesión como terminada (para no reprocesarla) y borra el audio si no se conserva."""
    sessions.mark_done(session)
    if not cfg.get("keep_audio"):
        shutil.rmtree(session, ignore_errors=True)


def process(session: Path) -> dict:
    cfg = config.load()
    meta = sessions.begin_processing(session)
    meta["user_notes"] = sessions.user_notes(session)
    # Con notas escritas a mano nunca se descarta: sería perder trabajo del usuario.
    if meta["duration"] < cfg["min_meeting_seconds"] and not meta["user_notes"]:
        sessions.discard(session)
        return {"ok": False, "discarded": True, "reason": f"Muy corta: mínimo {cfg['min_meeting_seconds']} s"}

    emit(progress="transcribe", pct=0)
    if cfg["whisper"]["device"] == "cpu":
        wait_for_memory(WHISPER_RAM_GB.get(cfg["whisper"]["model"], 0))
    tracks = [("others", session / "system.pcm"), ("me", session / "mic.pcm")]
    segments, lang, wmetrics = transcribe(tracks, cfg["whisper"],
                                          progress=lambda pct: emit(progress="transcribe", pct=pct))
    gc.collect()
    lang = lang or cfg["whisper"].get("language") or "en"
    me, others = llm._labels(lang, cfg.get("user_name", ""))
    meta["me"] = me
    for s in segments:
        s["who"] = me if s["who"] == "me" else others
    segments = drop_echo(segments, me, others)
    log.info("Transcripción: %d segmentos, idioma %s, %s", len(segments), lang, wmetrics)
    if not segments and not meta["user_notes"]:
        _finish(session, cfg)
        return {"ok": False, "discarded": True, "reason": "No se detectó voz"}

    emit(progress="notes")
    lines = [f"[{notes.fmt_ts(s['start'])}] {s['who']}: {s['text']}" for s in segments]
    data, lmetrics = write_notes(cfg, lines, lang, meta) if lines else (llm.empty_notes(), {})
    no_summary = bool(lines) and not llm.has_content(data)
    if not data["title"]:
        data["title"] = notes.fallback_title(segments, lang)

    fmt = cfg.get("format", "md")
    path = notes.save(notes.render(data, segments, meta, lang, fmt), data["title"], meta, Path(cfg["notes_dir"]), fmt)
    log.info("Guardado %s", path)
    try:
        with open(DATA_DIR / "metrics.jsonl", "a", encoding="utf-8") as f:  # para ajustar el perfil con datos reales
            f.write(json.dumps({"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "duration": meta["duration"],
                                "whisper": wmetrics, "llm": lmetrics}) + "\n")
    except OSError:  # la nota ya está guardada: fallar aquí la crearía otra vez al reintentar
        log.exception("No se pudieron guardar las métricas")
    _finish(session, cfg)
    return {"ok": True, "path": str(path), "title": data["title"], "no_summary": no_summary, "warning": lmetrics.get("warning", "")}


def redo(path: Path, template: str) -> dict:
    """Nuevo resumen a partir de la transcripción de una nota. Se guarda aparte: la original no se toca."""
    cfg = config.load()
    note = library.read(path)
    segments = library.segments(note.text) if note else []
    if not segments:
        return {"ok": False, "reason": "La nota no tiene transcripción"}
    if not has_llm(cfg):
        return {"ok": False, "reason": "No hay modelo de notas instalado"}
    emit(progress="notes")
    meta = {**library.metadata(note), "template": template, "user_notes": library.user_notes(note.text)}
    lang = meta["lang"]
    who = {s["who"] for s in segments}
    default_me, _ = llm._labels(lang, "")
    name = meta.get("me") or (cfg.get("user_name") if cfg.get("user_name") in who else default_me)
    meta["me"] = name
    lines = [f"[{notes.fmt_ts(s['start'])}] {s['who']}: {s['text']}" for s in segments]
    data, metrics = write_notes({**cfg, "user_name": name}, lines, lang, meta)
    if not metrics or not llm.has_content(data):
        return {"ok": False, "reason": metrics.get("warning") or "No se pudo rehacer el resumen"}
    data["title"] = data["title"] or note.title
    fmt = "txt" if path.suffix == ".txt" else "md"
    out = notes.save(notes.render(data, segments, meta, lang, fmt), data["title"], meta, path.parent, fmt)
    return {"ok": True, "path": str(out), "title": data["title"], "warning": metrics.get("warning", "")}


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # la app lee UTF-8; Windows usaría la codificación del sistema
    yield_cpu()
    try:
        if sys.argv[1] == "--redo":
            result = redo(Path(sys.argv[2]), sys.argv[3])
        else:
            result = process(Path(sys.argv[1]))
    except Exception as e:  # noqa: BLE001
        log.exception("Error procesando %s", sys.argv[1:])
        result = {"ok": False, "reason": str(e)}
    emit(**result)


if __name__ == "__main__":
    main()

"""Prueba de punta a punta del modo manual (Windows), con la ventana real.

Comprueba que:
1. en modo manual aparece el botón "Grabar" y NO se graba aunque una app de
   reunión tenga el micrófono abierto;
2. el clic en "Grabar" inicia la grabación y el clic en ⏹ la procesa y guarda la nota;
3. el menú (clic derecho) trae la opción de detección automática y activarla
   oculta el botón; un cambio externo en config.json vuelve a modo manual.

Usa una carpeta de datos temporal (no toca tu configuración ni tus notas): copia
tu config.json y enlaza tus modelos ya descargados.
Uso: .venv\\Scripts\\python.exe scripts\\e2e_manual.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
from pathlib import Path

REAL_HOME = Path(os.environ.get("ESCRIBA_HOME") or Path(os.environ["LOCALAPPDATA"]) / "Escriba")
TMP = Path(tempfile.mkdtemp(prefix="escriba-e2e-manual-"))
os.environ["ESCRIBA_HOME"] = str(TMP)
cfg_real = json.loads((REAL_HOME / "config.json").read_text(encoding="utf-8"))
cfg_real.update(auto_detect=False, notes_dir=str(TMP / "notas"), apps={"Teams (simulado)": ["python.exe"]})
(TMP / "config.json").write_text(json.dumps(cfg_real), encoding="utf-8")
subprocess.run(["cmd", "/c", "mklink", "/J", str(TMP / "models"), str(REAL_HOME / "models")],
               check=True, capture_output=True)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from escriba import config  # noqa: E402
from escriba.app import App  # noqa: E402
from escriba.ui import W  # noqa: E402

SPEECH = ("Hola Pedro. Revisemos el presupuesto del trimestre. "
          "Pedro, ¿puedes mandar el reporte de gastos? Sí, te lo envío el lunes. "
          "Decidimos recortar el gasto en viajes un veinte por ciento. "
          "Queda pendiente saber si contratamos otro analista.")
FAKE_TEAMS = ("import soundcard as sc,time\n"
              "with sc.default_microphone().recorder(samplerate=16000,channels=1) as r:\n"
              " t=time.time()\n while time.time()-t<8: r.record(1600)")
TTS = ("Add-Type -AssemblyName System.Speech; $s=New-Object System.Speech.Synthesis.SpeechSynthesizer; "
       "$v=$s.GetInstalledVoices()|?{$_.VoiceInfo.Culture.Name -like 'es*'}|select -First 1; "
       f"if($v){{$s.SelectVoice($v.VoiceInfo.Name)}}; $s.Rate=-1; $s.Speak('{SPEECH}')")

menu_labels: list[str] = []
tk.Menu.tk_popup = lambda self, x, y: menu_labels.extend(  # no abrir el menú modal: solo leerlo
    self.entrycget(i, "label") for i in range(self.index("end") + 1) if self.type(i) != "separator")

app = App(config.load())
results: list[tuple[bool, str]] = []


def check(ok: bool, what: str):
    results.append((bool(ok), what))
    print(("  OK  " if ok else "  FALLO ") + what, flush=True)


def on_main(fn):
    """Ejecuta fn en el hilo de Tk y espera a que termine."""
    done = threading.Event()
    app.events.put(lambda: (fn(), done.set()))
    done.wait(5)


def click(x: int, y: int = 22, button: int = 1):
    def do():
        c = app.pill.c
        if button == 3:
            c.event_generate("<Button-3>", x=x, y=y, rootx=c.winfo_rootx() + x, rooty=c.winfo_rooty() + y)
        else:
            c.event_generate("<ButtonPress-1>", x=x, y=y)
            c.event_generate("<ButtonRelease-1>", x=x, y=y)
    on_main(do)


def wait_for(cond, timeout: float) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.3)
    return False


def scenario():
    time.sleep(1.5)
    print("1) Modo manual", flush=True)
    check(app.pill.state == "idle", f"se ve el botón «Grabar» (estado: {app.pill.state})")
    helper = subprocess.Popen([sys.executable, "-c", FAKE_TEAMS])
    time.sleep(7)
    check(app.rec is None, "con «Teams» usando el micrófono NO graba solo")
    helper.wait()

    print("2) Grabar con el botón", flush=True)
    click(40)
    check(wait_for(lambda: app.rec is not None, 3), f"el clic en «Grabar» inicia la grabación ({app.pill.state})")
    subprocess.run(["powershell", "-NoProfile", "-Command", TTS])
    wait_for(lambda: app.rec is not None and app.rec.elapsed() > 22, 15)
    click(W - 26)  # botón ⏹
    check(wait_for(lambda: app.rec is None and app.processing > 0, 3), "el clic en ⏹ detiene y empieza a procesar")
    t0 = time.time()
    wait_for(lambda: app.processing == 0, 300)
    final = app.pill.c.itemcget(app.pill.text, "text")
    check(app.pill.state == "done", f"nota lista en {time.time() - t0:.0f} s: «{final}»")
    notes = list((TMP / "notas").glob("*.md"))
    check(len(notes) == 1, f"nota guardada: {notes[0].name if notes else 'ninguna'}")
    if notes:
        body = notes[0].read_text(encoding="utf-8")
        print("     " + "\n     ".join(body.split("<details>")[0].strip().splitlines()[:22]), flush=True)
    check(wait_for(lambda: app.pill.state == "idle", 12), "después vuelve al botón «Grabar»")

    print("3) Menú y configuración", flush=True)
    click(40, button=3)
    check("Detectar reuniones automáticamente" in menu_labels, f"menú con clic derecho: {menu_labels}")
    on_main(lambda: (app.auto_var.set(True), app._menu_auto()))  # = marcar la casilla del menú
    check(config.load()["auto_detect"] is True, "la casilla guarda auto_detect=true en config.json")
    check(wait_for(lambda: app.pill.state == "hidden", 4), "en automático el botón se oculta")
    time.sleep(1.1)  # que cambie la hora de modificación del archivo
    c = config.load()
    c["auto_detect"] = False
    config.save(c)  # = `python -m escriba modo manual` o editar config.json a mano
    check(wait_for(lambda: app.pill.state == "idle" and not app.auto, 4),
          "un cambio externo en config.json vuelve a modo manual sin reiniciar")

    ok = all(r for r, _ in results)
    print(f"\n{sum(r for r, _ in results)}/{len(results)} comprobaciones correctas", flush=True)
    app.events.put(app.root.quit)
    app.exit_code = 0 if ok else 1


threading.Thread(target=scenario, daemon=True).start()
app.run()
os.rmdir(TMP / "models")  # quita solo el enlace (junction), nunca los modelos reales
shutil.rmtree(TMP, ignore_errors=True)
sys.exit(getattr(app, "exit_code", 1))

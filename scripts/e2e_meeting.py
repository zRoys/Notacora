"""Prueba de punta a punta en Windows: simula una reunión con la app real.

Un proceso auxiliar abre el micrófono (hace de "Teams") mientras la voz de
Windows lee un diálogo por los altavoces. La app debe detectarlo sola, grabar,
detenerse al "colgar", procesar y guardar la nota.
Uso: .venv\\Scripts\\python.exe scripts\\e2e_meeting.py
"""
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from escriba import config  # noqa: E402
from escriba.app import App  # noqa: E402
from escriba.detect import apps_using_mic  # noqa: E402

SPEECH = ("Buenos días a todos. Hoy revisamos el lanzamiento de la aplicación móvil. "
          "Carlos, ¿puedes terminar las pruebas de pago? Sí, las tengo listas para el jueves. "
          "María preparará la presentación para el cliente antes del martes. "
          "Decidimos lanzar el quince de enero. Queda pendiente definir el precio de la versión premium.")
FAKE_TEAMS = ("import soundcard as sc,time\n"
              "with sc.default_microphone().recorder(samplerate=16000,channels=1) as r:\n"
              " t=time.time()\n while time.time()-t<45: r.record(1600)")
TTS = ("Add-Type -AssemblyName System.Speech; $s=New-Object System.Speech.Synthesis.SpeechSynthesizer; "
       "$v=$s.GetInstalledVoices()|?{$_.VoiceInfo.Culture.Name -like 'es*'}|select -First 1; "
       f"if($v){{$s.SelectVoice($v.VoiceInfo.Name)}}; $s.Speak('{SPEECH}')")

cfg = config.load()
cfg["apps"] = {"Teams (simulado)": ["python.exe"]}
app = App(cfg)
t_proc = {}


def scenario():
    helper = subprocess.Popen([sys.executable, "-c", FAKE_TEAMS])
    time.sleep(2.5)
    print("Detector ve:", [p.rsplit("\\", 1)[-1] for p in apps_using_mic()], flush=True)
    time.sleep(3)
    print("¿Grabando sola?", app.rec is not None, "| píldora:", app.pill.state, flush=True)
    subprocess.run(["powershell", "-NoProfile", "-Command", TTS])
    helper.wait()
    t_end = time.time()
    while app.processing == 0 and time.time() - t_end < 40:
        time.sleep(0.5)
    print(f"Se detuvo sola {time.time() - t_end:.0f} s después de colgar", flush=True)
    t_proc["start"] = time.time()
    seen = set()
    while app.processing > 0:
        txt = app.pill.c.itemcget(app.pill.text, "text")
        if txt not in seen:
            seen.add(txt)
            print("  píldora:", txt, flush=True)
        time.sleep(0.5)
    time.sleep(1)
    print(f"Procesado en {time.time() - t_proc['start']:.0f} s · píldora final: {app.pill.state} · "
          f"{app.pill.c.itemcget(app.pill.text, 'text')}", flush=True)
    app.events.put(app.root.quit)


threading.Thread(target=scenario, daemon=True).start()
app.root.after(300, app.poll)
app.root.after(300, app.tick)
app.root.mainloop()

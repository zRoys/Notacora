"""Proceso residente: vigila el micrófono, graba las reuniones y lanza el worker.

En reposo solo lee cada ~1.5 s qué apps usan el micrófono (unos 40-60 MB de RAM).
Los modelos se cargan en un proceso aparte (worker) que termina al acabar.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import queue
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path

from . import config
from .config import IS_MAC, IS_WIN, SESSIONS_DIR, get_logger
from .detect import meeting_app
from .recorder import Recorder
from .ui import Pill

log = get_logger("app")
NO_WINDOW = 0x08000000 if IS_WIN else 0
ROOT_DIR = Path(__file__).resolve().parents[1]


def fmt(sec: float) -> str:
    sec = int(sec)
    return f"{sec // 3600:d}:{sec % 3600 // 60:02d}:{sec % 60:02d}" if sec >= 3600 else f"{sec // 60:02d}:{sec % 60:02d}"


def open_file(path: str) -> None:
    if IS_WIN:
        os.startfile(path)  # noqa: S606
    else:
        subprocess.Popen(["open" if IS_MAC else "xdg-open", path])


def console_python() -> str:
    exe = Path(sys.executable)
    return str(exe.with_name("python.exe")) if exe.name.lower() == "pythonw.exe" else str(exe)


class App:
    def __init__(self, cfg: dict | None = None):
        self.cfg = cfg or config.load()
        config.ensure_dirs(self.cfg)
        self.root = tk.Tk()
        self.root.withdraw()
        self.pill = Pill(self.root, self.toggle_pause, self.manual_stop)
        self.events: queue.Queue = queue.Queue()
        self.rec: Recorder | None = None
        self.session: Path | None = None
        self.app_name = ""
        self.started_at: dt.datetime | None = None
        self.active_since: float | None = None
        self.inactive_since: float | None = None
        self.suppressed = False  # detenida a mano: no regrabar hasta que acabe esa reunión
        self.processing = 0

    # ---------------------------------------------------------- detección
    def poll(self):
        try:
            self._poll_once()
        except Exception:  # noqa: BLE001
            log.exception("Error en la detección")
        self.root.after(int(self.cfg["poll_seconds"] * 1000), self.poll)

    def _poll_once(self):
        now = time.monotonic()
        app = meeting_app(self.cfg)
        if app:
            self.inactive_since = None
            self.active_since = self.active_since or now
            if self.rec is None and not self.suppressed and now - self.active_since >= self.cfg["start_after_seconds"]:
                self.start(app)
        else:
            self.active_since = None
            self.suppressed = False
            if self.rec is not None:
                self.inactive_since = self.inactive_since or now
                if now - self.inactive_since >= self.cfg["stop_after_seconds"]:
                    self.stop()

    def tick(self):
        if self.rec is not None and all(t.error for t in self.rec.tracks):
            log.error("Ninguna pista de audio pudo grabar; se cancela la sesión")
            self.rec.stop()
            self.rec, self.session, self.suppressed = None, None, True
            self._flash("error", "No se pudo grabar el audio")
        if self.rec is not None:
            label = "En pausa" if self.rec.paused else "Grabando"
            self.pill.set_text(f"{label} · {fmt(self.rec.elapsed())}")
            self.pill.pulse()
        while not self.events.empty():
            self.events.get()()
        self.root.after(500, self.tick)

    # ------------------------------------------------------------ sesión
    def start(self, app: str):
        self.started_at = dt.datetime.now()
        self.session = SESSIONS_DIR / self.started_at.strftime("%Y%m%d-%H%M%S")
        self.session.mkdir(parents=True, exist_ok=True)
        self.app_name = app
        self.rec = Recorder(self.session)
        self.rec.start()
        log.info("Reunión detectada en %s: grabando en %s", app, self.session)
        self.pill.show("recording", "Grabando · 00:00")

    def toggle_pause(self):
        if self.rec is None:
            return
        if self.rec.paused:
            self.rec.resume()
            self.pill.show("recording", f"Grabando · {fmt(self.rec.elapsed())}")
        else:
            self.rec.pause()
            self.pill.show("paused", f"En pausa · {fmt(self.rec.elapsed())}")

    def manual_stop(self):
        if self.rec is not None:
            self.suppressed = True
            self.stop()

    def stop(self):
        rec, session = self.rec, self.session
        self.rec, self.session, self.inactive_since = None, None, None
        duration = rec.stop()
        meta = {"app": self.app_name, "start": self.started_at.isoformat(timespec="seconds"),
                "duration": round(duration, 1)}
        (session / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
        log.info("Reunión terminada (%s s). Procesando…", meta["duration"])
        self.pill.show("processing", "Preparando…")
        self.processing += 1
        threading.Thread(target=self._run_worker, args=(session,), daemon=True).start()

    # ------------------------------------------------------------ worker
    def _run_worker(self, session: Path):
        result = {"ok": False, "reason": "el procesamiento terminó sin resultado"}
        try:
            proc = subprocess.Popen([console_python(), "-m", "escriba.worker", str(session)],
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                    encoding="utf-8", creationflags=NO_WINDOW, cwd=str(ROOT_DIR))
            for line in proc.stdout:
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if "progress" in msg:
                    self.events.put(lambda m=msg: self._progress(m))
                elif "ok" in msg:
                    result = msg
            proc.wait()
        except Exception as e:  # noqa: BLE001
            log.exception("No se pudo ejecutar el worker")
            result = {"ok": False, "reason": str(e)}
        self.events.put(lambda: self._worker_done(result))

    def _progress(self, msg: dict):
        if self.rec is not None or self.pill.state != "processing":
            return
        if msg["progress"] == "transcribe":
            self.pill.set_text(f"Transcribiendo… {msg.get('pct', 0)} %")
        elif msg["progress"] == "notes":
            self.pill.set_text("Escribiendo notas…")

    def _flash(self, state: str, text: str, click=None, ms: int = 6000):
        self.pill.show(state, text, click)
        self.root.after(ms, lambda: self.pill.state == state and self.pill.hide())

    def _worker_done(self, result: dict):
        self.processing -= 1
        log.info("Resultado: %s", result)
        if self.rec is not None:  # ya empezó otra reunión: no tapar su píldora
            return
        if result.get("ok"):
            title, path = result["title"], result["path"]
            short = title if len(title) <= 22 else title[:21] + "…"
            self._flash("done", f"✓ {short}", click=lambda: open_file(path), ms=10000)
        else:
            reason = result.get("reason", "error")
            self._flash("error", reason if len(reason) <= 27 else reason[:26] + "…")

    def run(self):
        log.info("Escriba iniciado. Vigilando: %s", ", ".join(self.cfg["apps"]))
        self.root.after(500, self.poll)
        self.root.after(500, self.tick)
        self.root.mainloop()


def single_instance() -> socket.socket:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", 47391))
    except OSError:
        print("Escriba ya está corriendo.")
        sys.exit(0)
    return s


def main():
    _lock = single_instance()  # noqa: F841
    App().run()

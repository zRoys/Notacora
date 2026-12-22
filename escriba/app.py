"""Proceso residente: vigila el micrófono, graba las reuniones y lanza el worker.

Dos modos (`auto_detect` en config.json, o clic derecho en la píldora):
- automático: cada ~1.5 s lee qué apps usan el micrófono y graba solo (unos 40-60 MB de RAM);
- manual: no vigila nada; muestra un botón flotante "Grabar" y graba solo cuando lo pulsas.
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

from . import config, sessions
from .config import CONFIG_PATH, IS_MAC, IS_WIN, SAMPLE_RATE, SESSIONS_DIR, get_logger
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
        self.auto = bool(self.cfg.get("auto_detect", True))
        self.auto_var = tk.BooleanVar(value=self.auto)
        self.pill = Pill(self.root, self.toggle_pause, self.manual_stop, on_record=self.manual_start,
                         menu={"auto_var": self.auto_var, "on_auto": self._menu_auto,
                               "on_folder": lambda: open_file(self.cfg["notes_dir"]),
                               "on_quit": self.quit, "can_quit": self._can_quit})
        self._cfg_mtime = self._config_mtime()
        self.events: queue.Queue = queue.Queue()
        self.rec: Recorder | None = None
        self.session: Path | None = None
        self.app_name = ""
        self.started_at: dt.datetime | None = None
        self.active_since: float | None = None
        self.inactive_since: float | None = None
        self.suppressed = False  # detenida a mano: no regrabar hasta que acabe esa reunión
        self.processing = 0
        self._worker_lock = threading.Lock()  # un solo worker a la vez: los modelos ocupan mucha RAM

    # ---------------------------------------------------------- detección
    def poll(self):
        try:
            if self.auto:  # en modo manual no se consulta el micrófono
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
            self.suppressed = True
            if max(t.written for t in self.rec.tracks) >= self.cfg["min_meeting_seconds"] * SAMPLE_RATE:
                log.error("Se perdieron las dos pistas de audio; se procesa lo grabado hasta ahora")
                self.stop()
            else:
                log.error("Ninguna pista de audio pudo grabar; se cancela la sesión")
                self.rec.stop()
                self.rec, self.session = None, None
                self._flash("error", "No se pudo grabar el audio")
        if self.rec is not None:
            self.pill.set_text(self._rec_text())
            self.pill.pulse()
        while not self.events.empty():
            self.events.get()()
        self._watch_config()
        self.root.after(500, self.tick)

    # -------------------------------------------------------------- modo
    @staticmethod
    def _config_mtime() -> float:
        try:
            return CONFIG_PATH.stat().st_mtime
        except OSError:
            return 0.0

    def _watch_config(self):
        """Aplica sin reiniciar un cambio de `auto_detect` hecho en config.json o con `escriba modo`."""
        mtime = self._config_mtime()
        if mtime == self._cfg_mtime:
            return
        self._cfg_mtime = mtime
        try:
            auto = bool(config.load().get("auto_detect", True))
        except Exception:  # noqa: BLE001  (archivo a medio escribir: se reintenta en el próximo cambio)
            return
        if auto != self.auto:
            self.set_auto(auto, persist=False)

    def _menu_auto(self):
        self.set_auto(self.auto_var.get())

    def set_auto(self, auto: bool, persist: bool = True):
        self.auto = auto
        self.auto_var.set(auto)
        self.active_since = self.inactive_since = None
        self.suppressed = False
        self.cfg["auto_detect"] = auto
        if persist:
            disk = config.load()
            disk["auto_detect"] = auto
            config.save(disk)
            self._cfg_mtime = self._config_mtime()
        log.info("Modo %s", "automático" if auto else "manual")
        if self.rec is None and self.pill.state in ("idle", "hidden"):
            if auto:
                self._flash("done", "Detección automática: sí", ms=2500)
            else:
                self.rest()

    def rest(self):
        """Píldora en reposo: botón "Grabar" en modo manual, oculta en automático."""
        if self.rec is not None or self.pill.state == "processing":
            return
        if self.auto:
            self.pill.hide()
        else:
            self.pill.show("idle")

    def _can_quit(self) -> bool:
        return self.rec is None and self.processing == 0

    def quit(self):
        if self._can_quit():
            log.info("Escriba cerrado desde el menú")
            self.root.quit()

    # ------------------------------------------------------------ sesión
    def manual_start(self):
        if self.rec is None:
            self.start("Manual")

    def start(self, app: str):
        self.started_at = dt.datetime.now()
        self.session = SESSIONS_DIR / self.started_at.strftime(sessions.ID_FORMAT)
        self.session.mkdir(parents=True, exist_ok=True)
        self.app_name = app
        # Se guarda ya: si la app se cierra de golpe, la reunión se recupera al volver a abrirla.
        sessions.write_meta(self.session, {"app": app, "start": self.started_at.isoformat(timespec="seconds"),
                                           "status": "recording"})
        self.rec = Recorder(self.session)
        self.rec.start()
        log.info("Grabando (%s) en %s", app, self.session)
        self.pill.show("recording", "Grabando · 00:00")

    def _rec_text(self) -> str:
        """Texto de la píldora; avisa si falló una de las dos pistas."""
        failed = {t.label for t in self.rec.tracks if t.error}
        if "me" in failed:
            label = "⚠ Sin tu voz"
        elif "others" in failed:
            label = "⚠ Solo tu voz"
        else:
            label = "En pausa" if self.rec.paused else "Grabando"
        return f"{label} · {fmt(self.rec.elapsed())}"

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
                "duration": round(duration, 1), "status": "pending"}
        sessions.write_meta(session, meta)
        log.info("Reunión terminada (%s s). Procesando…", meta["duration"])
        self.pill.show("processing", "Preparando…")
        self.processing += 1
        threading.Thread(target=self._run_worker, args=(session,), daemon=True).start()

    # ------------------------------------------------------------ worker
    def recover(self):
        """Procesa en segundo plano las reuniones que quedaron a medias (cierre inesperado o fallo)."""
        todo = sessions.pending(SESSIONS_DIR, bool(self.cfg.get("keep_audio")))
        if not todo:
            return
        log.info("Recuperando %d reunión(es) sin terminar", len(todo))
        self.processing += len(todo)
        threading.Thread(target=lambda: [self._run_worker(s, quiet=True) for s in todo], daemon=True).start()

    def _run_worker(self, session: Path, quiet: bool = False):
        """`quiet`: recuperación; no ocupa la píldora mientras procesa, solo avisa al terminar."""
        with self._worker_lock:
            result = self._work(session, quiet)
        self.events.put(lambda: self._worker_done(result, quiet))

    def _work(self, session: Path, quiet: bool) -> dict:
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
                    if not quiet:
                        self.events.put(lambda m=msg: self._progress(m))
                elif "ok" in msg:
                    result = msg
            proc.wait()
        except Exception as e:  # noqa: BLE001
            log.exception("No se pudo ejecutar el worker")
            result = {"ok": False, "reason": str(e)}
        return result

    def _progress(self, msg: dict):
        if self.rec is not None or self.pill.state != "processing":
            return
        if msg["progress"] == "transcribe":
            self.pill.set_text(f"Transcribiendo… {msg.get('pct', 0)} %")
        elif msg["progress"] == "notes":
            self.pill.set_text("Escribiendo notas…")

    def _flash(self, state: str, text: str, click=None, ms: int = 6000):
        self.pill.show(state, text, click)
        self.root.after(ms, lambda: self.pill.state == state and self.rest())

    def _worker_done(self, result: dict, quiet: bool = False):
        self.processing -= 1
        log.info("Resultado: %s", result)
        if self.rec is not None:  # ya empezó otra reunión: no tapar su píldora
            return
        if quiet and (result.get("discarded") or self.pill.state == "processing"):
            return
        if result.get("ok"):
            title, path = result["title"], result["path"]
            short = title if len(title) <= 22 else title[:21] + "…"
            self._flash("done", f"✓ {short}", click=lambda: open_file(path), ms=10000)
        else:
            reason = result.get("reason", "error")
            self._flash("error", reason if len(reason) <= 27 else reason[:26] + "…")

    def run(self):
        if self.auto:
            log.info("Escriba iniciado (automático). Vigilando: %s", ", ".join(self.cfg["apps"]))
        else:
            log.info("Escriba iniciado (manual): graba solo con el botón")
            self.root.after(300, self.rest)
        self.recover()  # antes de poder grabar: aquí ninguna sesión está en curso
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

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
from tkinter import messagebox

from . import autostart, config, library, sessions, templates, theme, tray
from .config import CONFIG_PATH, DATA_DIR, IS_MAC, IS_WIN, SAMPLE_RATE, SESSIONS_DIR, get_logger
from .detect import meeting_app
from .recorder import Recorder
from .ui import Pill, QuickNotes, recording_label
from .edit_dialog import EditDialog
from .window import MainWindow, Settings, confirm

log = get_logger("app")
NO_WINDOW = 0x08000000 if IS_WIN else 0
ROOT_DIR = Path(__file__).resolve().parents[1]
UI_STATE = DATA_DIR / "ui.json"
PORT = 47391  # solo en este equipo: evita dos Notacora a la vez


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
    editor: EditDialog | None = None  # la nota que se está corrigiendo

    def __init__(self, cfg: dict | None = None):
        self.cfg = cfg or config.load()
        config.ensure_dirs(self.cfg)
        theme.enable_hidpi()
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title("Notacora")
        # Con pythonw no hay consola: sin esto, un error en la interfaz no dejaría rastro.
        self.root.report_callback_exception = self._ui_error
        self.auto = bool(self.cfg.get("auto_detect", True))
        self._cfg_mtime = self._config_mtime()
        self.events: queue.Queue = queue.Queue()
        self.rec: Recorder | None = None
        self.session: Path | None = None
        self.app_name = ""
        self.started_at: dt.datetime | None = None
        self.active_since: float | None = None
        self.inactive_since: float | None = None
        self.suppressed = False  # detenida a mano: no regrabar hasta que acabe esa reunión
        self.processing = 0  # todo lo que está en cola, incluidas las recuperaciones
        self.foreground = 0  # solo lo que pidió el usuario: es lo que muestra la píldora
        self.redoing = False
        self.progress_text = ""
        self.progress_pct: int | None = None
        self.failed: Path | None = None  # sesión cuyo procesamiento falló: se puede reintentar
        self.notice = ""  # último aviso breve, para la ventana
        self.writing_since: float | None = None
        self.template = self.cfg.get("template") or templates.DEFAULT
        self._worker_lock = threading.Lock()  # un solo worker a la vez: los modelos ocupan mucha RAM
        self._build_ui()
        self.settings: Settings | None = None
        self.tray: tray.Tray | None = None  # se crea al arrancar

    def _build_ui(self):
        theme.use(self.cfg.get("theme"))
        theme.init(self.root)
        self.pill = Pill(self.root, self.toggle_pause, self.manual_stop, on_record=self.manual_start,
                         on_note=self.toggle_notes, on_menu=self._fill_menu, position=load_ui_state().get("pill"),
                         on_moved=lambda pos: save_ui_state(pill=pos))
        self.notes = QuickNotes(self.root, self.pill, self._save_user_notes)
        self.window = MainWindow(self)

    def _change_theme(self):
        """Vuelve a crear las ventanas con los colores nuevos, sin perder lo que había en ellas."""
        self.notes.flush()
        if not self.window.leave():
            return
        pill, notes, window = self.pill, self.notes, self.window
        self._build_ui()
        if pill.state != "hidden":
            self.pill.show(pill.state, pill.text_shown(), pill.click_action())
        self.notes.restore(notes)
        self.window.restore(window)
        for old in (pill, notes, window):
            old.destroy()

    def _ui_error(self, *exc):
        log.error("Error en la interfaz", exc_info=exc)
        self.warn("Algo falló; detalle en escriba.log")

    def warn(self, text: str):
        """Aviso breve. Si se graba o procesa, no tapa ese estado: queda solo en el registro."""
        log.warning("Aviso: %s", text)
        if self.rec is None and not self.foreground:
            self._flash("error", text)

    # ------------------------------------------------------------- menú
    def _fill_menu(self, menu: tk.Menu):
        menu.add_command(label="Ver notas", command=self.window.show)
        kinds = tk.Menu(menu, tearoff=0)
        self._template_var = tk.StringVar(value=self.template)
        for key, t in templates.load_all().items():
            kinds.add_radiobutton(label=t["name"], value=key, variable=self._template_var,
                                  command=lambda k=key: self.set_template(k))
        menu.add_cascade(label="Tipo de reunión", menu=kinds)
        if self.rec is not None:
            menu.add_separator()
            menu.add_command(label="Descartar esta grabación…", command=self.discard)
        menu.add_separator()
        self._auto_var = tk.BooleanVar(value=self.auto)
        menu.add_checkbutton(label="Detectar reuniones automáticamente", variable=self._auto_var,
                             command=lambda: self.set_auto(self._auto_var.get()))
        menu.add_command(label="Ajustes…", command=self.open_settings)
        can_quit = self.can_quit()
        menu.add_command(label="Salir de Notacora" if can_quit else "Salir (espera a que termine)",
                         command=self.quit, state="normal" if can_quit else "disabled")

    def open_file(self, path: str):
        try:
            open_file(path)
        except OSError as e:
            messagebox.showerror("Notacora", f"No se pudo abrir:\n{e}", parent=self.window.win)

    def window_closed(self):
        """La primera vez que se cierra la ventana, avisa de que Notacora sigue abierto y dónde."""
        if self.tray and not load_ui_state().get("tray_tip"):
            self.tray.notify("Sigo aquí, junto al reloj. Haz clic en el icono para abrirme.")
            save_ui_state(tray_tip=True)

    def open_folder(self):
        self.open_file(self.cfg["notes_dir"])

    def open_settings(self):
        if self.settings and self.settings.win.winfo_exists():
            self.settings.win.lift()
            self.settings.win.focus_force()
        else:
            self.settings = Settings(self, self.root)

    def pick_theme(self, key: str):
        """Cambia el tema al momento, también en la ventana de ajustes desde la que se elige."""
        self.save_settings({"theme": key})
        if (old := self.settings) and old.win.winfo_exists():
            self.settings = Settings(self, self.root, old)
            old.win.destroy()

    def edit_note(self, note: library.Note):
        if self.editor and self.editor.win.winfo_exists():  # una a la vez: puede tener cambios sin guardar
            self.editor.win.deiconify()
            self.editor.win.lift()
            self.editor.win.focus_force()
        else:
            self.editor = EditDialog(self, note, confirm)

    def save_settings(self, changes: dict):
        """Escribe solo lo que cambió, sobre lo que haya en disco. El worker relee la configuración."""
        disk = config.merge(config.load(), changes)
        config.save(disk)
        self._cfg_mtime = self._config_mtime()
        self.cfg = config.merge(self.cfg, changes)
        if "theme" in changes and theme.PALETTES.get(changes["theme"], {}).get("name") != theme.C.name:
            self._change_theme()
        elif "notes_dir" in changes and self.window.visible:
            self.window.refresh()

    def set_template(self, key: str):
        """Se aplica a la reunión en curso y queda para las siguientes."""
        self.template = key
        self.save_settings({"template": key})
        if self.session is not None:
            sessions.write_meta(self.session, {**sessions.read_meta(self.session), "template": key})
        if self.window.visible:
            self.window.refresh_state()

    def status(self) -> tuple[str, str]:
        """(texto, tipo) para la ventana principal."""
        if self.rec is not None:
            return self._rec_text(), "rec"
        if self.processing:
            step = 1 if self.progress_pct is not None else 2 if self.writing_since is not None and not self.redoing else 0
            return (f"Paso {step} de 2 · " if step else "") + self._busy_text(), "busy"
        if self.failed is not None:
            return "No se pudo crear la nota. El audio sigue guardado.", "error"
        if self.notice:
            return self.notice, ""
        return ("Detección automática activada" if self.auto else ""), ""

    def _busy_text(self) -> str:
        if self.writing_since is not None:
            return f"{self.progress_text} {fmt(time.monotonic() - self.writing_since)}"
        return self.progress_text or "Procesando…"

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
        try:
            self._tick()
        except Exception:  # noqa: BLE001  (si se corta el ciclo, la app se queda congelada)
            log.exception("Error al actualizar la interfaz")
        self.root.after(500, self.tick)

    def _tick(self):
        if self.rec is not None and all(t.error for t in self.rec.tracks):
            self.suppressed = True
            self.notes.flush()
            recorded = max(t.written for t in self.rec.tracks) >= self.cfg["min_meeting_seconds"] * SAMPLE_RATE
            if recorded or sessions.has_user_notes(self.session):
                log.error("Se perdieron las dos pistas de audio; se procesa lo grabado hasta ahora")
                self.stop()
            else:
                log.error("Ninguna pista de audio pudo grabar; se cancela la sesión")
                self._cancel()
                self._flash("error", "No se pudo grabar el audio")
        if self.rec is not None:
            self.pill.set_text(self._rec_text())
            self.pill.pulse()
        elif self.pill.state == "processing":
            self.pill.set_text(self._busy_text())
        if self.window.visible:
            self.window.refresh_state()
        if self.tray:
            self.tray.refresh("rec" if self.rec else "busy" if self.processing else "idle", self.auto, self.can_quit())
        while not self.events.empty():
            event = self.events.get()
            try:
                event()
            except Exception:  # noqa: BLE001  (los demás eventos se atienden igual)
                log.exception("Error al atender un evento")
        self._watch_config()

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
        except Exception as e:  # noqa: BLE001  (se reintenta en el próximo cambio)
            log.warning("config.json no se puede leer: %s", e)
            self.warn("config.json tiene un error")
            return
        if auto != self.auto:
            self.set_auto(auto, persist=False)

    def set_auto(self, auto: bool, persist: bool = True):
        self.auto = auto
        self.active_since = self.inactive_since = None
        self.suppressed = False
        self.cfg["auto_detect"] = auto
        if persist:
            self.save_settings({"auto_detect": auto})
        log.info("Modo %s", "automático" if auto else "manual")
        if self.rec is None and self.pill.state in ("idle", "hidden"):
            if auto:
                self._flash("done", "Detección automática: sí", ms=2500)
            else:
                self.rest()

    def rest(self):
        """Píldora en reposo: oculta. Solo queda el botón "Grabar" en modo manual si no hay icono junto al reloj."""
        if self.rec is not None:
            return
        if self.foreground:
            self.pill.show("processing", self._busy_text())
        elif self.auto or self.tray:
            self.pill.hide()
        else:
            self.pill.show("idle")

    def can_quit(self) -> bool:
        return self.rec is None and self.processing == 0

    def quit(self):
        if self.can_quit() and self.editor and self.editor.win.winfo_exists() and not self.editor.close():
            return
        if self.can_quit() and not self.window.leave():
            return
        if self.can_quit():  # con la pregunta abierta pudo empezar una reunión
            log.info("Notacora cerrada desde el menú")
            if self.settings and self.settings.models:
                self.settings.models.close()  # corta una descarga y apaga Ollama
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
                                           "status": "recording", "template": self.template})
        self.rec = Recorder(self.session)
        self.rec.start()
        log.info("Grabando (%s) en %s", app, self.session)
        self.pill.show("recording", "Grabando · 00:00")
        self._meter()

    def _rec_text(self) -> str:
        failed = {t.label for t in self.rec.tracks if t.error}
        # Sin una sola señal del micrófono en 15 s: silenciado en Windows o dispositivo equivocado.
        silent = self.rec.elapsed() > 15 and not next(t for t in self.rec.tracks if t.label == "me").heard
        return f"{recording_label(failed, self.rec.paused, silent)} · {fmt(self.rec.elapsed())}"

    def _meter(self):
        if self.rec is not None:
            levels = {t.label: t.level() for t in self.rec.tracks}
            self.pill.set_levels(**levels)
            if self.window.visible:
                self.window.set_levels(**levels)
            self.root.after(120, self._meter)

    def toggle_notes(self):
        if self.rec is not None:
            self.notes.toggle()

    def _save_user_notes(self, text: str) -> bool:
        if self.session is None:
            return False
        try:
            sessions.write_user_notes(self.session, text)
        except OSError:
            log.exception("No se pudieron guardar los apuntes")
            return False
        return True

    def _cancel(self):
        """Detiene la grabación y la borra."""
        rec, session = self.rec, self.session
        self.notes.reset(save=False)
        self.rec, self.session, self.inactive_since = None, None, None
        rec.stop()
        sessions.discard(session)

    def discard(self):
        rec = self.rec
        if rec is None or not confirm(
                self.root, "¿Descartar esta grabación?",
                "Se borrarán el audio y tus apuntes de esta reunión. No se puede deshacer.",
                "Descartar grabación", "Seguir grabando"):
            return
        if self.rec is rec:  # pudo terminar (y empezar otra) mientras el diálogo estaba abierto
            self.suppressed = True
            self._cancel()
            log.info("Grabación descartada por el usuario")
            self.rest()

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
        self.notes.reset()  # guarda lo último que se escribió, aún en esta sesión
        self.rec, self.session, self.inactive_since = None, None, None
        duration = rec.stop()
        minimum = self.cfg["min_meeting_seconds"]
        if duration < minimum and not sessions.has_user_notes(session):
            # Sin pasar por el worker: tendría que esperar a que acabe la nota anterior, y parecería colgada.
            sessions.discard(session)
            log.info("Grabación descartada: %.1f s, mínimo %s", duration, minimum)
            self._flash("error", f"Muy corta: mínimo {minimum} s")
            return
        meta = {"app": self.app_name, "start": self.started_at.isoformat(timespec="seconds"),
                "duration": round(duration, 1), "status": "pending",
                "template": self.template}
        sessions.write_meta(session, meta)
        log.info("Reunión terminada (%s s). Procesando…", meta["duration"])
        self._process(session)

    def retry(self):
        session, self.failed = self.failed, None
        if session is not None and session.exists():
            self._process(session)
        elif self.rec is None:
            self.rest()

    def discard_failed(self):
        session = self.failed
        if session is not None and confirm(
                self.root, "¿Borrar este audio?",
                "Es la única copia de la reunión que no se pudo procesar. No se puede deshacer.",
                "Borrar audio", "Conservar") and self.failed == session:
            self.failed = None
            sessions.discard(session)
            if self.pill.state == "error":
                self.rest()

    def _process(self, session: Path):
        self.progress_text, self.progress_pct, self.writing_since = "Preparando…", None, None
        if self.rec is None:
            self.pill.show("processing", self.progress_text)
        self.processing += 1
        self.foreground += 1
        threading.Thread(target=self._run_worker, args=(session,), daemon=True).start()

    def redo(self, path: str, template: str):
        """Rehace el resumen de una nota ya guardada con otro tipo de reunión."""
        if self.redoing:
            return
        self.redoing = True
        self.processing += 1
        self.foreground += 1
        if self.foreground == 1:
            self.progress_text, self.progress_pct, self.writing_since = "Preparando…", None, None
            if self.rec is None:
                self.pill.show("processing", self.progress_text)

        def work():
            with self._worker_lock:
                result = self._work(["--redo", path, template], quiet=False)
            self.events.put(lambda: self._worker_done(result))
            self.events.put(lambda: setattr(self, "redoing", False))

        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------ worker
    def recover(self):
        """Procesa en segundo plano las reuniones que quedaron a medias (cierre inesperado o fallo)."""
        exhausted = sessions.exhausted(SESSIONS_DIR)
        if exhausted:  # ya no se reintentan solas, pero el usuario debe poder decidir
            self.failed = exhausted[0]
        todo = sessions.pending(SESSIONS_DIR, bool(self.cfg.get("keep_audio")))
        if not todo:
            return
        log.info("Recuperando %d reunión(es) sin terminar", len(todo))
        self.processing += len(todo)
        threading.Thread(target=lambda: [self._run_worker(s, quiet=True) for s in todo], daemon=True).start()

    def _run_worker(self, session: Path, quiet: bool = False):
        """`quiet`: recuperación; no ocupa la píldora mientras procesa, solo avisa al terminar."""
        with self._worker_lock:
            result = self._work([str(session)], quiet)
        self.events.put(lambda: self._worker_done(result, quiet, session))

    def _work(self, args: list[str], quiet: bool) -> dict:
        result = {"ok": False, "reason": "el procesamiento terminó sin resultado"}
        try:
            proc = subprocess.Popen([console_python(), "-m", "escriba.worker", *args],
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
            if proc.returncode:  # p. ej. el sistema lo cerró por falta de memoria
                log.error("El worker terminó con código %s: %s", proc.returncode, args)
        except Exception as e:  # noqa: BLE001
            log.exception("No se pudo ejecutar el worker")
            result = {"ok": False, "reason": str(e)}
        return result

    def _progress(self, msg: dict):
        self.progress_pct = msg.get("pct", 0) if msg["progress"] == "transcribe" else None
        if msg["progress"] == "transcribe":
            self.progress_text, self.writing_since = f"Transcribiendo… {msg.get('pct', 0)} %", None
        elif msg["progress"] == "memory":
            self.progress_text, self.writing_since = "Esperando memoria libre: cierra algún programa", None
        elif msg["progress"] == "notes":
            part = f" {msg['part']}/{msg['parts']}" if msg.get("parts", 1) > 1 else ""
            self.progress_text = f"Escribiendo notas{part}…"
            self.writing_since = self.writing_since or time.monotonic()

    def _flash(self, state: str, text: str, click=None, ms: int = 6000):
        self.pill.show(state, text, click)
        self.notice = text if state == "error" else ""
        self._flash_id = flash = object()

        def end():
            if self._flash_id is flash:
                self.notice = ""
                if self.pill.state == state:
                    self.rest()

        self.root.after(ms, end)

    def _worker_done(self, result: dict, quiet: bool = False, session: Path | None = None):
        self.processing -= 1
        if not quiet:
            self.foreground -= 1
        self.progress_text, self.progress_pct, self.writing_since = "", None, None
        failed = not result.get("ok") and not result.get("discarded") and session is not None and session.exists()
        if failed:
            self.failed = session
        log.info("Resultado: %s", result)
        path = result.get("path")
        if path and self.window.visible:
            # Si está escribiendo en otra nota, no se le cambia: lo que teclee iría a parar a la nueva.
            self.window.refresh(select=None if self.rec is not None or quiet or self.window.typing else path)
        if self.rec is not None:  # ya empezó otra reunión: no tapar su píldora
            return
        if quiet and (result.get("discarded") or self.foreground):
            return
        if result.get("ok"):
            title = "Sin resumen: ver texto" if result.get("no_summary") else result["title"]
            short = title if len(title) <= 24 else title[:23] + "…"
            self._flash("done", f"{'⚠' if result.get('no_summary') else '✓'} {short}",
                        click=lambda: self._open_note(path), ms=12000)
            self.notice = result.get("warning", "")
        elif failed:  # se queda a la vista hasta que el usuario decida
            self.pill.show("error", "Falló. Clic: reintentar", self.retry)
        else:
            reason = result.get("reason", "error")
            self._flash("error", reason if len(reason) <= 31 else reason[:30] + "…")
            self.notice = reason  # en la ventana cabe entero

    def _open_note(self, path: str):
        self.window.show(path)
        self.rest()

    def run(self, show_window: bool = False):
        autostart.rename_old()
        self.tray = tray.create(self)
        if self.auto:
            log.info("Notacora iniciada (automático). Vigilando: %s", ", ".join(self.cfg["apps"]))
        else:
            log.info("Notacora iniciada (manual): graba solo cuando se le pide")
            self.root.after(300, self.rest)
        if show_window:
            self.root.after(300, self.window.show)
        self.recover()  # antes de poder grabar: aquí ninguna sesión está en curso
        self.root.after(500, self.poll)
        self.root.after(500, self.tick)
        try:
            self.root.mainloop()
        finally:
            if self.tray:
                self.tray.stop()  # si no, el icono se queda hasta pasar el ratón por encima


def load_ui_state() -> dict:
    try:
        state = json.loads(UI_STATE.read_text(encoding="utf-8"))
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):  # aún no existe o está dañado
        return {}


def save_ui_state(**changes) -> None:
    try:
        UI_STATE.write_text(json.dumps({**load_ui_state(), **changes}), encoding="utf-8")
    except OSError:
        log.warning("No se pudo guardar el estado de la interfaz")


def single_instance(show: bool = True) -> socket.socket:
    """Si Notacora ya está abierto, le pide que muestre su ventana y termina."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", PORT))
        s.listen(2)
        return s
    except OSError:
        s.close()
    if show:
        try:
            with socket.create_connection(("127.0.0.1", PORT), timeout=3) as c:
                c.sendall(b"show")
        except OSError:  # versión anterior, sin este aviso
            pass
    print("Notacora ya está corriendo.")
    sys.exit(0)


def ask_to_quit(timeout: float = 15) -> bool:
    """Pide a la app abierta que se cierre (antes de actualizar). False si sigue abierta: está ocupada."""
    asked, deadline = False, time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", PORT), timeout=2) as c:
                if not asked:
                    c.sendall(b"quit")
                    asked = True
        except OSError:
            return True  # ya nadie atiende
        time.sleep(0.5)
    return False


def listen(lock: socket.socket, app: App) -> None:
    """Atiende a las siguientes veces que se abre Notacora (acceso directo)."""
    while True:
        try:
            conn, _ = lock.accept()
            with conn:
                conn.settimeout(2)
                message = conn.recv(16)
                if message == b"show":
                    app.events.put(lambda: app.window.show())
                elif message == b"quit":
                    app.events.put(app.quit)  # no hace nada si está grabando o procesando
        except socket.timeout:
            continue
        except OSError:
            time.sleep(1)


def main(show_window: bool = True):
    lock = single_instance(show_window)
    app = App()
    threading.Thread(target=listen, args=(lock, app), daemon=True).start()
    app.run(show_window)

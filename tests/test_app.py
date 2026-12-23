"""Lógica de la app sin abrir ventanas: la píldora y la ventana son dobles."""
import queue
import sys
import types

import pytest

pytest.importorskip("tkinter")
try:
    import soundcard  # noqa: F401
except Exception:  # noqa: BLE001  (sin servidor de audio, p. ej. en CI)
    sys.modules["soundcard"] = types.ModuleType("soundcard")

from escriba import app as app_mod, blocks, library, notes, sessions  # noqa: E402
from test_sessions import make  # noqa: E402


class FakePill:
    state = "idle"

    def show(self, state, text="", click=None):
        self.state, self.text, self.click = state, text, click

    def hide(self):
        self.state = "hidden"

    def set_text(self, text):
        self.text = text


class FakeRec:
    paused = False
    tracks = []
    stopped = False

    def stop(self):
        self.stopped = True
        return 60


@pytest.fixture
def app(tmp_path, monkeypatch):
    a = app_mod.App.__new__(app_mod.App)
    a.cfg = {"keep_audio": False, "notes_dir": str(tmp_path)}
    a.root = types.SimpleNamespace(after=lambda ms, fn: a.timers.append(fn))
    a.timers, a.events = [], queue.Queue()
    a.pill = FakePill()
    a.pill.win = None
    a.notes = types.SimpleNamespace(reset=lambda **k: None)
    a.window = types.SimpleNamespace(visible=False, leave=lambda: True)
    a.rec = a.session = a.failed = a.writing_since = a.inactive_since = a.progress_pct = None
    a.foreground = 0
    a.settings = None
    a.notice, a.tray = "", None
    a.processing, a.progress_text, a.auto, a.redoing, a.suppressed = 0, "", False, False, False
    monkeypatch.setattr(a, "_watch_config", lambda: None)
    monkeypatch.setattr(app_mod, "SESSIONS_DIR", tmp_path / "sessions")
    (tmp_path / "sessions").mkdir()
    return a


def test_pill_leaves_processing_when_a_recovery_finishes_last(app):
    app.processing, app.foreground, app.pill.state = 2, 1, "processing"
    app._worker_done({"ok": True, "path": "x", "title": "Reunión"})
    app._worker_done({"ok": True, "path": "y", "title": "Recuperada"}, quiet=True)
    assert app.processing == 0 and app.pill.state != "processing"


def test_pill_leaves_processing_when_last_recovery_is_discarded(app):
    app.processing, app.foreground, app.pill.state = 2, 1, "processing"
    app._worker_done({"ok": True, "path": "x", "title": "Reunión"})
    assert app.pill.state == "done"  # la reunión del usuario se anuncia aunque quede otra en cola
    app._worker_done({"ok": False, "discarded": True}, quiet=True)
    app.timers[-1]()
    assert app.pill.state == "idle"


def test_discard_never_touches_a_newer_recording(app, tmp_path, monkeypatch):
    old, new = make(tmp_path, "vieja"), make(tmp_path, "nueva")
    app.rec, app.session = FakeRec(), old

    def answer(*a, **k):  # mientras el diálogo está abierto termina una reunión y empieza otra
        app.rec, app.session = FakeRec(), new
        return True

    monkeypatch.setattr(app_mod, "confirm", answer)
    app.discard()
    assert new.exists() and not app.rec.stopped


@pytest.mark.parametrize("typed", [False, True])
def test_short_recording_does_not_wait_for_the_note_in_progress(app, monkeypatch, typed):
    sent = []
    monkeypatch.setattr(app, "_process", sent.append)
    app.cfg["min_meeting_seconds"] = 90  # FakeRec dura 60
    app.app_name, app.template, app.started_at = "Manual", "general", app_mod.dt.datetime.now()
    app.rec, app.session = FakeRec(), make(app_mod.SESSIONS_DIR, "corta")
    session = app.session
    if typed:
        sessions.write_user_notes(session, "acordar precio")
    app.stop()
    assert app.rec is None
    if typed:  # con apuntes nunca se descarta
        assert sent == [session] and session.exists()
    else:
        assert not sent and not session.exists() and app.notice == "Muy corta: mínimo 90 s"


def test_tick_survives_a_failing_event(app):
    done = []
    app.events.put(lambda: 1 / 0)
    app.events.put(lambda: done.append(1))
    app.tick()
    assert done == [1] and app.tick in app.timers


def test_meeting_that_used_all_attempts_is_offered_for_retry(app):
    s = make(app_mod.SESSIONS_DIR, "agotada", {"status": "pending", "attempts": sessions.MAX_ATTEMPTS})
    app.recover()
    assert app.failed == s


NOTE = {"title": "T", "summary": "s", "action_items": [{"task": "Medir", "owner": "", "due": ""}]}
META = {"app": "Teams", "start": "2026-12-18T10:30:00", "duration": 60}
SEGS = [{"start": 1, "who": "Yo", "text": "Hola"}]


def test_user_headings_survive_for_redo(tmp_path):
    typed = "antes\n## Decisiones mías\ndespués -- fin"
    n = library.read(notes.save(notes.render(NOTE, SEGS, {**META, "user_notes": typed}, "es"), "T", META, tmp_path))
    assert library.user_notes(n.text) == typed


def test_task_lines_match_the_file_with_unusual_separators(tmp_path):
    meta = {**META, "user_notes": "uno\u2028dos"}  # separador que traen algunos textos pegados
    n = library.read(notes.save(notes.render(NOTE, SEGS, meta, "es"), "T", META, tmp_path))
    rows = library.lines(library.body(n.text))
    (start, end, task), = blocks.shown(rows, True, "actions")
    new = blocks.apply(rows, [(start, end, task)], [task._replace(done=True)], True, "actions")
    assert [a for a, b in zip(rows, new) if a != b] == ["- [ ] Medir"] and new[start] == "- [x] Medir"


def test_window_shows_why_something_failed(app):
    app.processing = app.foreground = 1
    app._worker_done({"ok": False, "reason": "No se pudo rehacer el resumen"})
    assert app.status() == ("No se pudo rehacer el resumen", "")
    app.timers[-1]()
    assert app.status() == ("", "")


def test_titles_are_cut_only_when_they_do_not_fit():
    from escriba.window import fit

    assert fit("Reunión", 7, len) == "Reunión"
    assert fit("Reunión semanal", 9, len) == "Reunión…"
    assert fit("Reunión", 0, len) == "…"


def test_typed_notes_are_kept_when_they_cannot_be_saved():
    from escriba.ui import QuickNotes

    disk = {"ok": False, "saved": None}

    def save(text):
        if disk["ok"]:
            disk["saved"] = text
        return disk["ok"]

    class Box:
        content = "acordar precio"

        def get(self, *_):
            return self.content

        def delete(self, *_):
            self.content = ""

        def edit_reset(self):
            pass

    q = QuickNotes.__new__(QuickNotes)
    q.on_save, q._job, q._saved, q.box = save, None, "", Box()
    q.win = types.SimpleNamespace(after=lambda ms, fn: "job", after_cancel=lambda j: None, withdraw=lambda: None,
                                  deiconify=lambda: None, lift=lambda: None)
    q.help = types.SimpleNamespace(configure=lambda **k: None)
    q.reset()
    assert q.box.content == "acordar precio"  # falló el disco: no se borra lo escrito
    assert q._job is None  # la reunión terminó: no debe acabar en la siguiente
    disk["ok"] = True
    q.flush()
    assert disk["saved"] == "acordar precio"


def test_worker_that_dies_leaves_its_exit_code_in_the_log(app, monkeypatch, caplog):
    dead = types.SimpleNamespace(stdout=[], wait=lambda: 137, returncode=137)
    monkeypatch.setattr(app_mod.subprocess, "Popen", lambda *a, **k: dead)
    assert not app._work(["x"], quiet=True)["ok"]
    assert "137" in caplog.text


def test_unexpected_error_is_shown_not_only_logged(app):
    app._ui_error(ValueError, ValueError("x"), None)
    assert app.pill.state == "error" and app.notice


def test_note_saved_in_another_encoding_stays_in_the_list(tmp_path):
    (tmp_path / "2026-12-18 1030 - Reunion.md").write_bytes("# Reunión\n".encode("cp1252"))
    assert len(library.scan(tmp_path)) == 1


def test_nothing_floats_at_rest_when_there_is_a_tray_icon(app):
    app.rest()
    assert app.pill.state == "idle"  # sin icono, el botón es la única forma de grabar
    app.tray = object()
    app.rest()
    assert app.pill.state == "hidden"


def test_closing_the_window_says_where_escriba_is_only_once(app, tmp_path, monkeypatch):
    monkeypatch.setattr(app_mod, "UI_STATE", tmp_path / "ui.json")
    app_mod.save_ui_state(pill=[10, 20])
    said = []
    app.tray = types.SimpleNamespace(notify=said.append)
    app.window_closed()
    app.window_closed()
    assert len(said) == 1 and app_mod.load_ui_state()["pill"] == [10, 20]


@pytest.mark.parametrize("busy", [False, True])
def test_quit_request_closes_the_app_only_when_idle(app, monkeypatch, busy):
    import socket
    import threading

    lock = socket.create_server(("127.0.0.1", 0))
    monkeypatch.setattr(app_mod, "PORT", lock.getsockname()[1])
    app.rec = FakeRec() if busy else None
    app.root.quit = lock.close  # al cerrarse la app se libera el puerto

    def serve():
        conn, _ = lock.accept()
        with conn:
            assert conn.recv(16) == b"quit"
        app.quit()

    threading.Thread(target=serve, daemon=True).start()
    assert app_mod.ask_to_quit(timeout=4) is not busy
    lock.close()


def test_old_shortcuts_take_the_new_name(tmp_path, monkeypatch):
    from escriba import autostart

    monkeypatch.setattr(autostart, "IS_WIN", True)
    monkeypatch.setattr(autostart, "_startup_dir", lambda: tmp_path / "Startup")
    (tmp_path / "Startup").mkdir()
    (tmp_path / "Escriba.lnk").write_text("menú")
    autostart.rename_old()
    autostart.rename_old()
    assert autostart.menu_path().read_text() == "menú" and not (tmp_path / "Escriba.lnk").exists()
    assert not autostart.entry_path().exists()  # no activa el arranque a quien no lo tenía


def test_worker_answers_in_utf8_whatever_the_system_uses(tmp_path):
    """En Windows la salida iba en cp1252: con un acento en el título, la nota se guardaba y la app decía que falló."""
    import json
    import os
    import subprocess

    out = subprocess.run([sys.executable, "-m", "escriba.worker", "--redo", str(tmp_path / "x.md"), "general"],
                         cwd=app_mod.ROOT_DIR, env={**os.environ, "PYTHONIOENCODING": "cp1252"}, stdout=subprocess.PIPE).stdout
    assert json.loads(out.decode("utf-8"))["reason"] == "La nota no tiene transcripción"

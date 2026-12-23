"""La ventana principal de verdad, con notas de prueba. Sin pantalla (CI en Linux) se omite."""
import datetime as dt
import sys
import types

import pytest

tk = pytest.importorskip("tkinter")
try:
    import soundcard  # noqa: F401
except Exception:  # noqa: BLE001
    sys.modules["soundcard"] = types.ModuleType("soundcard")

from escriba import app as app_mod, config, library, notes, window  # noqa: E402

DATA = {"title": "Lanzamiento", "summary": "Fecha acordada.", "decisions": ["Salir el 15"], "participants": ["Ana"],
        "action_items": [{"task": "Probar pagos", "owner": "Ana", "due": "jueves"}, {"task": "Medir", "owner": "", "due": ""}]}
SEGS = [{"start": 3, "who": "Yo", "text": "Hablemos del presupuesto"}]


def save(folder, title, start, fmt="md", **data):
    meta = {"app": "Teams", "start": start.isoformat(timespec="seconds"), "duration": 60}
    return notes.save(notes.render({**DATA, "title": title, **data}, SEGS, meta, "es", fmt), title, meta, folder, fmt)


@pytest.fixture(params=["md", "txt"])
def win(request, tmp_path):
    now = dt.datetime.now().replace(microsecond=0)
    save(tmp_path, "Nueva", now, request.param)
    save(tmp_path, "Vieja", now - dt.timedelta(days=90), request.param, action_items=[], decisions=[])
    try:
        a = app_mod.App(config.merge(config.DEFAULTS, {"notes_dir": str(tmp_path)}))
    except tk.TclError:
        pytest.skip("sin pantalla")
    a.window.show()
    a.root.update()
    yield a.window
    a.root.destroy()


def text(w):
    """Lo que se ve, con los separadores como «|»."""
    return "".join("|" if kind == "image" else value for kind, value, _ in w.view.dump("1.0", "end", text=True, image=True))


def test_groups_by_day_and_then_by_month():
    today = dt.date(2026, 12, 23)
    names = [window.group(today - dt.timedelta(days=d), today) for d in (0, 1, 5, 90)]
    assert names == ["Hoy", "Ayer", "18 dic 2026", "Septiembre 2026"]


def test_each_tab_shows_its_part(win):
    assert win._title() == "Nueva" and "Fecha acordada" in text(win) and "presupuesto" not in text(win)
    assert "Teams" not in text(win) and "Teams" in win.facts["app"]["text"]
    win._show_tab("actions")
    assert "Probar pagos|jueves" in text(win) and "Medir" in text(win) and "Fecha acordada" not in text(win)
    win._show_tab("decisions")
    assert "Salir el 15" in text(win) and "Medir" not in text(win)
    win._show_tab("transcript")
    assert "presupuesto" in text(win)


def test_list_with_keyboard_filter_and_empty_tab(win):
    win._show_tab("actions")
    win.list._move(1)
    assert win.note.title == "Vieja" and "No hay tareas" in win.editor.hint["text"] and win.editor.hint.winfo_manager()
    win._set_filter("open")
    win._fill()
    assert [n.title for n in win.shown.values()] == ["Nueva"] and win.note.title == "Nueva"
    win.query.set("zzz")
    win._fill()
    assert win.note is None and win.list.selected is None
    win._clear_search()
    assert len(win.shown) == 2 and win.note


def test_task_is_marked_in_the_file_and_the_count_changes(win):
    win._show_tab("actions")
    next(iter(win.editor.boxes.values())).invoke()
    win.flush()
    assert library.read(win.note.path).open_tasks == 1 and win.tabs["actions"][0]["text"] == "Tareas (1)"


def test_search_opens_the_transcript_but_does_not_trap_you_there(win):
    win.query.set("presupuesto")
    win._fill()
    assert win.tab == "transcript" and win.view.tag_ranges("hit")
    win._show_tab("summary")
    assert win.tab == "summary" and "Fecha acordada" in text(win)


def test_theme_change_keeps_tab_filter_and_note(win):
    win._show_tab("decisions")
    win._set_filter("open")
    win.app.cfg["theme"] = "cielo"
    win.app._change_theme()
    new = win.app.window
    assert (new.tab, new.filter, new.note.title) == ("decisions", "open", "Nueva") and "Salir el 15" in text(new)


def test_theme_applies_when_picked_and_keeps_unsaved_settings(win, tmp_path, monkeypatch):
    app = win.app
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(app_mod, "CONFIG_PATH", tmp_path / "config.json")
    app.open_settings()
    before = app.settings
    before.name.set("Roy")
    before.auto.set(False)
    before.theme.set("Blanco y azul")
    before._theme_picked(None)
    after = app.settings
    assert window.C.name == "Blanco y azul" and config.load()["theme"] == "cielo" and not before.win.winfo_exists()
    assert (after.name.get(), after.auto.get(), after.theme.get()) == ("Roy", False, "Blanco y azul")
    assert after._values() != after._initial and app.auto  # lo demás sigue esperando a «Guardar»
    after._save()
    assert not app.auto and config.load()["user_name"] == "Roy" and config.load()["theme"] == "cielo"

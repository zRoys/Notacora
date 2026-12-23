"""Escribir sobre la nota con formato, en la ventana de verdad."""
import random
import sys

import pytest

from test_window import save, text, win  # noqa: F401
from escriba import blocks, library, window
from escriba.blocks import Block


@pytest.fixture
def ed(win):  # noqa: F811
    if win.note.path.suffix == ".txt":
        pytest.skip("igual en los dos formatos")
    win.editor.load([Block("p", "uno"), Block("li", "dos"), Block("p", "")])
    return win.editor


def at(ed, n, c=0):
    ed._go(n, c + ed._lead(n))


def write(ed, words):
    for ch in words:
        ed.type(ch)


def press(ed, name, **kw):
    e = type("E", (), {"state": 0, "keysym": name, "char": "", **kw})
    return {"Return": ed._enter, "BackSpace": ed._backspace, "Delete": ed._delete_key}[name](e)


def kinds(ed):
    assert len(ed.blocks) == int(ed.view.index("end-1c").split(".")[0])
    return [(b.kind, b.text) for b in ed.blocks]


def test_markers_become_format_while_typing(ed):
    at(ed, 3)
    write(ed, "## Plan")
    press(ed, "Return")
    write(ed, "- pan")
    press(ed, "Return")
    write(ed, "[] leche **fría** ya")
    assert kinds(ed)[2:] == [("h2", "Plan"), ("li", "pan"), ("task", "leche **fría** ya")]
    assert "*" not in ed.view.get("1.0", "end") and "#" not in ed.view.get("1.0", "end")
    press(ed, "Return")
    press(ed, "Return")  # vacío: sale de la lista
    write(ed, "a - b")
    assert kinds(ed)[-1] == ("p", "a - b")


def test_enter_and_backspace_split_and_join(ed):
    at(ed, 2, 1)
    press(ed, "Return")
    assert kinds(ed)[1:3] == [("li", "d"), ("li", "os")]
    press(ed, "BackSpace")  # quita la viñeta
    assert kinds(ed)[2] == ("p", "os")
    press(ed, "BackSpace")  # une
    assert kinds(ed) == [("p", "uno"), ("li", "dos"), ("p", "")]
    ed.type("X")
    assert kinds(ed)[1] == ("li", "dXos")
    at(ed, 1, 3)
    press(ed, "Delete")
    assert kinds(ed)[0] == ("p", "unodXos")


def test_undo_and_redo_restore_the_format_too(ed):
    before = kinds(ed)
    at(ed, 3)
    write(ed, "- x")
    after = kinds(ed)
    for _ in range(5):
        ed._travel(ed._undo, ed._redo)
    assert kinds(ed) == before
    for _ in range(5):
        ed._travel(ed._redo, ed._undo)
    assert kinds(ed) == after


def test_selection_bold_copy_and_paste(ed):
    ed.view.tag_add("sel", "1.0", "1.3")
    ed._toggle_bold()
    assert kinds(ed)[0] == ("p", "**uno**")
    ed._select_all()
    ed._copy()
    assert ed.view.clipboard_get() == "**uno**\n- dos"
    at(ed, 3)
    ed.paste("## T\r\n\r\n- [x] a\nb")
    assert [(b.kind, b.text, b.done) for b in ed.blocks[2:]] == [("h2", "T", False), ("task", "a", True), ("p", "b", False)]
    ed.view.tag_add("sel", "1.1", "4.2")
    ed.type("Z")
    assert kinds(ed)[0][1].replace("*", "") == "uZ" and len(ed.blocks) == 2


def test_task_keeps_owner_and_date(ed):
    ed.load([Block("task", "**Ana**: Probar (fecha: jueves)")])
    at(ed, 1, 4)
    write(ed, "Ya ")
    assert ed.blocks[0].text == "**Ana**: Ya Probar (fecha: jueves)"
    ed._go(1, ed._end(1))
    write(ed, " 3")
    assert ed.blocks[0].text == "**Ana**: Ya Probar (fecha: jueves 3)"
    at(ed, 1, 4)
    press(ed, "BackSpace")  # quita el separador: el nombre pasa a ser texto
    assert ed.blocks[0].text == "**Ana** Ya Probar (fecha: jueves 3)"


def test_saved_by_itself_and_only_that_line(win):  # noqa: F811
    before = win.note.text.split("\n")
    ed = win.editor
    n = next(i for i, b in enumerate(ed.blocks, 1) if b.text == "Fecha acordada.")
    ed._go(n, 5)
    write(ed, " ya")
    win.win.after(window.SAVE_AFTER + 200, win.win.quit)
    win.win.mainloop()
    after = library.read(win.note.path).text.split("\n")
    assert win.saved["text"].startswith("Guardado") and [b for a, b in zip(before, after) if a != b] == ["Fecha ya acordada."]
    assert len(before) == len(after) and int(ed.view.index("insert").split(".")[0]) == n  # sin mover el cursor


def test_title_transcript_and_new_task_reach_the_file(win):  # noqa: F811
    win.title.insert("end-1c", " versión")
    win.title.update()
    win._show_tab("transcript")
    ed = win.editor
    ed._go(1, ed._end(1))
    write(ed, " anual")
    ed._go(1, ed._said(1) + 7)
    press(ed, "Return")
    win.list._move(1)  # otra nota: se guarda sola
    win._show_tab("actions")
    write(win.editor, "Llamar")
    win.hide()
    new, old = (library.read(n.path) for n in win.items)
    assert new.title == "Nueva versión" == win.items[0].title and old.open_tasks == 1
    assert [(s["start"], s["who"], s["text"]) for s in library.segments(new.text)] == [(3, "Yo", "Hablemo"), (3, "Yo", "s del presupuesto anual")]


def test_a_finished_meeting_does_not_steal_the_note_being_written(win, tmp_path):  # noqa: F811
    note = win.note
    other = str(win.items[1].path)
    write(win.editor, "Z")
    win.app.processing = 1
    win.app._worker_done({"ok": True, "path": other, "title": "Vieja"})
    assert win.note.path == note.path
    win.show(other)  # abrirla a propósito, sí
    assert str(win.note.path) == other and "Z" in library.read(note.path).text.replace("RESUMEN", "").upper()


def test_changed_outside_asks_and_never_overwrites_silently(win, monkeypatch):  # noqa: F811
    asked = []
    monkeypatch.setattr(window, "confirm", lambda *a: asked.append(a[1]) and False)
    path = win.note.path
    write(win.editor, "Mío ")
    other = win.note.text.replace("Fecha acordada", "Otra cosa")
    path.write_text(other, encoding="utf-8")
    win.flush()
    win.win.update()
    assert asked == ["La nota cambió mientras escribías"] and library.read(path).text == other and "Otra cosa" in text(win)
    write(win.editor, "Mío ")
    path.write_text(other + "\n", encoding="utf-8")
    monkeypatch.setattr(window, "confirm", lambda *a: True)
    assert win.flush() and "mío" in library.read(path).text.lower()


def test_what_cannot_be_saved_stays_on_screen(win, monkeypatch):  # noqa: F811
    monkeypatch.setattr(window, "confirm", lambda *a: False)
    note, before = win.note, win.note.text
    monkeypatch.setattr(library, "replace", lambda *a, **k: (_ for _ in ()).throw(OSError(28, "Disco lleno")))
    write(win.editor, "Z")
    win.list._move(1)
    assert win.note is note and win.list.selected == str(note.path) and "Disco lleno" in win.saved["text"]
    assert "Z" in win.view.get("1.0", "end") and note.path.read_text(encoding="utf-8") == before


def test_real_keys(ed):
    v = ed.view
    v.focus_force()
    v.update()
    if v.focus_get() is not v:
        pytest.skip("la ventana no recibe el teclado")
    at(ed, 1, 3)
    for key in ("<Key-a>", "<Return>", "<Key-b>", "<Left>", "<Left>", "<Key-c>", "<Control-k>", "<Home>", "<Control-Right>"):
        v.event_generate(key)
    v.update()
    assert kinds(ed)[:3] == [("p", "unoac"), ("p", "b"), ("li", "dos")]


@pytest.mark.parametrize("base", ["p", "task", "say"])
def test_screen_and_blocks_never_drift_apart(ed, base):
    """Teclas al azar: lo que se ve se lee igual que lo que se guardaría, y deshacerlo todo vuelve al principio."""
    rnd = random.Random(7)
    first = {"p": [Block("h2", "Resumen"), Block("p", "a **b** c"), Block("li", "x"), Block("task", "**Ana**: y (fecha: z)", True)],
             "task": [Block("task", "**Ana**: y (fecha: z)"), Block("task", "w")],
             "say": [Block("say", "Yo: hola a todos", ts="00:01"), Block("say", "Ana: bien", ts="00:05")]}[base]
    ed.load(first, "p" if base == "say" else base)
    v = ed.view
    for step in range(1500):
        n = rnd.randint(1, len(ed.blocks))
        ed._go(n, rnd.randint(0, ed._end(n)))
        if rnd.random() < .15:
            m = rnd.randint(1, len(ed.blocks))
            a, b = sorted([ed._cursor(), (m, rnd.randint(0, ed._end(m)))])
            v.tag_add("sel", "%d.%d" % a, "%d.%d" % b)
        do = rnd.choice(["type"] * 5 + ["Return", "BackSpace", "BackSpace", "Delete", "word", "bold", "paste", "undo", "toggle"])
        if do == "type":
            write(ed, rnd.choice(["a", " ", "ñ b", "**k**", "- ", "[] ", "## ", ": "]))
        elif do == "word":
            press(ed, rnd.choice(["BackSpace", "Delete"]), state=4)
        elif do == "bold":
            ed._toggle_bold()
        elif do == "paste":
            ed.paste(rnd.choice(["q", "- q\nr", "## s\n\n[x] t"]))
        elif do == "undo":
            ed._travel(ed._undo, ed._redo)
        elif do == "toggle":
            ed._toggle_here()
        else:
            press(ed, do)
        assert len(ed.blocks) == int(v.index("end-1c").split(".")[0]), (step, do)
        for i, b in enumerate(ed.blocks, 1):
            assert ed._md(i, ed._lead(i)) == b.text, (step, do, i, b)
            assert b.kind != "say" or (b.ts and ": " in b.text), (step, do, b)
        if len(ed.blocks) > 12:
            ed.load(first, "p" if base == "say" else base)
    assert len(ed.boxes) == sum(b.kind == "task" for b in ed.blocks)
    if base != "say":
        rows = blocks.apply(["# T", ""], [], ed.blocks, True)
        assert [b.text for _, _, b in blocks.shown(rows, True, "summary")] or not any(b.text.strip() for b in ed.blocks)

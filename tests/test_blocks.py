"""De bloques a archivo: solo cambia lo que se tocó."""
import pytest

from escriba import library, notes
from escriba.blocks import Block, apply, parse, rows_of, shown, with_title

DATA = {"title": "Lanzamiento", "summary": "Fecha acordada.", "topics": [{"heading": "Avance", "points": ["Pagos **listos**", "Falta tienda"]}],
        "decisions": ["Salir el 15"], "participants": ["Ana"],
        "action_items": [{"task": "Probar", "owner": "Ana", "due": "jueves"}, {"task": "Medir", "owner": "", "due": ""}]}
META = {"app": "Teams", "start": "2026-12-18T10:30:00", "duration": 60}


def rows(fmt="md", **data):
    text = notes.render({**DATA, **data}, [{"start": 1, "who": "Yo", "text": "Hola"}], META, "es", fmt)
    return library.lines(library.body(text))


@pytest.mark.parametrize("fmt", ["md", "txt"])
@pytest.mark.parametrize("tab", ["summary", "actions", "decisions"])
def test_nothing_changes_if_nothing_was_edited(fmt, tab):
    r, md = rows(fmt), fmt == "md"
    seen = shown(r, md, tab)
    assert seen and apply(r, seen, [b for _, _, b in seen], md, tab) == r
    assert all(rows_of(b, md) == r[a:z] for a, z, b in seen)


@pytest.mark.parametrize("fmt", ["md", "txt"])
def test_edit_add_and_remove_touch_only_their_lines(fmt):
    r, md = rows(fmt), fmt == "md"
    seen = shown(r, md, "actions")
    a, b = (x for _, _, x in seen)
    new = apply(r, seen, [a, Block("task", "Nueva"), b._replace(done=True), Block("task", " ")], md, "actions")
    dash = "- " if md else ""
    at = r.index(f"{dash}[ ] Medir")
    assert new == [*r[:at], f"{dash}[ ] Nueva", f"{dash}[x] Medir", *r[at + 1:]]
    assert apply(r, seen, [b], md, "actions") == [x for x in r if "Probar" not in x]


def test_new_blocks_are_separated_so_other_programs_do_not_join_them():
    r = ["# T", "", "- uno", "- dos"]
    seen = shown(r, True, "summary")
    old = [b for _, _, b in seen]
    assert apply(r, seen, [*old, Block("li", "tres")], True) == [*r, "- tres"]
    assert apply(r, seen, [*old, Block("p", "fin"), Block("h2", "Más")], True) == [*r, "", "fin", "", "## Más"]
    assert apply(r, seen, [old[0], Block("p", "dos")], True) == ["# T", "", "- uno", "", "dos"]


@pytest.mark.parametrize("fmt", ["md", "txt"])
def test_first_task_of_a_note_creates_its_section(fmt):
    r, md = rows(fmt, action_items=[]), fmt == "md"
    new = apply(r, [], [Block("task", "Llamar")], md, "actions")
    assert [b.text for _, _, b in shown(new, md, "actions")] == ["Llamar"]
    assert "Pendientes" in [b.text for _, _, b in shown(new, md, "summary")] and new[:3] == r[:3]


def test_parse_and_title():
    assert [parse(x).kind for x in ("## A", "### A", "- a", "- [x] a", "[ ] a", "a", "#a")] == ["h2", "h3", "li", "task", "task", "p", "p"]
    assert with_title(["Uno", "===", "x"], "Título") == ["Título", "======", "x"] and with_title(["# Uno"], "Dos") == ["# Dos"]
    assert with_title(["# Uno"], "") == ["# Uno"]

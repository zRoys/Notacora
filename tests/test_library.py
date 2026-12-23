import json

import pytest

from escriba import config, library, llm, notes, sessions, templates, worker
from test_llm_flow import FakeClient, LINES
from test_sessions import S, env, make  # noqa: F401

DATA = {"title": "Migración a AWS", "summary": "Se eligió **Athena**.", "topics": [], "decisions": ["Usar Athena"],
        "action_items": [{"task": "Cotizar", "owner": "Ana", "due": ""}, {"task": "Medir", "owner": "", "due": ""}],
        "open_questions": [], "participants": ["Ana"]}
SEGS = [{"start": 3, "who": "Roy", "text": "Hola: empezamos"}, {"start": 3700, "who": "Otros", "text": "Revisión de costos"}]
META = {"app": "Teams -- web", "start": "2026-12-18T10:30:00", "duration": 3725, "template": "cliente", "me": "Roy",
        "user_notes": "ojo con el presupuesto\n- pedir IAM"}


@pytest.mark.parametrize("fmt", ["md", "txt"])
@pytest.mark.parametrize("lang", ["es", "en"])
def test_note_round_trip(tmp_path, fmt, lang):
    path = notes.save(notes.render(DATA, SEGS, META, lang, fmt), DATA["title"], META, tmp_path, fmt)
    n = library.read(path)
    assert (n.title, n.open_tasks, n.duration) == ("Migración a AWS", 2, "1:02:05")
    assert library.segments(n.text) == SEGS
    assert library.user_notes(n.text) == META["user_notes"]
    assert "Hola" not in library.body(n.text) and "Cotizar" in library.body(n.text)
    info = library.metadata(n)
    assert (info["lang"], info["duration"], info["app"]) == (lang, 3725, "Teams -- web")
    if fmt == "md":
        assert info["me"] == "Roy" and "-- web" not in n.text.splitlines()[-1]


def test_scan_ignores_other_files_and_search_folds_accents(tmp_path):
    notes.save(notes.render(DATA, SEGS, META, "es"), "Uno", META, tmp_path)
    notes.save("# Daily\n", "Dos", {**META, "start": "2026-12-19T09:00:00"}, tmp_path)
    (tmp_path / "lista.md").write_text("migracion", encoding="utf-8")
    items = library.scan(tmp_path)
    assert [n.title for n in items] == ["Daily", "Migración a AWS"]
    assert [n.title for n in library.search(items, "MIGRACION revision")] == ["Migración a AWS"]
    assert library.search(items, " ") == items and library.search(items, "zzz") == []
    assert library.scan(tmp_path / "no-existe") == []


def test_toggle_task_only_changes_that_line(tmp_path):
    p = tmp_path / "n.md"
    p.write_bytes("# T\r\n- [ ] **Ana**: x [ ] y\r\nfin".encode())
    line = "- [ ] **Ana**: x [ ] y"
    assert library.toggle_task(p, 1, line)
    assert p.read_bytes() == "# T\r\n- [x] **Ana**: x [ ] y\r\nfin".encode()
    assert not library.toggle_task(p, 1, line)  # el archivo ya cambió: no se toca
    assert library.toggle_task(p, 1, line.replace("[ ]", "[x]", 1)) and b"- [ ] **Ana**" in p.read_bytes()


def test_custom_templates(tmp_path, monkeypatch):
    monkeypatch.setattr(templates, "TEMPLATES_DIR", tmp_path)
    (tmp_path / "retro.json").write_text('{"name": "Retro", "focus": "Focus on improvements."}', encoding="utf-8")
    (tmp_path / "rota.json").write_text("{", encoding="utf-8")
    assert templates.load_all()["retro"]["name"] == "Retro" and "rota" not in templates.load_all()
    assert templates.get("retro")["focus"] == "Focus on improvements."
    assert templates.get("borrada")["focus"] == templates.get(None)["focus"] == ""


def test_focus_and_user_notes_reach_the_model_within_budget():
    c = FakeClient()
    llm.make_notes(c, LINES * 6, "es", "", "d", 1400, 4096, template={"focus": "FOCO"}, user_notes="n" * 9000)
    last = c.calls[-1]
    assert last["system"].endswith("13. FOCO") and "n" * llm.MAX_USER_NOTES in last["user"]
    budget = int((4096 - llm.RESERVED_TOKENS) * llm.CHARS_PER_TOKEN)
    assert all(len(x["user"]) < budget + 300 for x in c.calls)


def test_typed_notes_survive_short_or_silent_meeting(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(worker, "transcribe", lambda *a, **k: ([], None, {}))
    d = make(env.root, "20261218-110000", {"status": "recording"}, seconds=2)
    sessions.write_user_notes(d, "llamar a Marta")
    r = worker.process(d)
    assert r["ok"] and "llamar a Marta" in open(r["path"], encoding="utf-8").read()


def test_discarded_session_is_never_recovered(tmp_path):
    d = make(tmp_path, "a", {"status": "recording"})
    (d / "meta.json").write_text(json.dumps({"status": "discarded"}), encoding="utf-8")
    assert sessions.pending(tmp_path, False) == [] and not d.exists()


def test_redo_writes_a_new_note(env, monkeypatch, tmp_path):  # noqa: F811
    seen = {}

    def fake(cfg, lines, lang, meta):
        seen.update(meta, lines=lines, user=cfg["user_name"])
        return {**llm.empty_notes(), "title": "Nuevo", "summary": "s"}, {"model": "m"}

    monkeypatch.setattr(worker, "write_notes", fake)
    path = notes.save(notes.render(DATA, SEGS, META, "es"), "Viejo", META, tmp_path)
    before = path.read_bytes()
    r = worker.redo(path, "clase")
    assert r["ok"] and path.read_bytes() == before
    assert (seen["template"], seen["user"], seen["lines"][0]) == ("clase", "Roy", "[00:03] Roy: Hola: empezamos")
    assert library.metadata(library.read(library.Path(r["path"])))["template"] == "clase"
    monkeypatch.setattr(worker, "write_notes", lambda *a: (llm.empty_notes(), {}))
    assert not worker.redo(path, "clase")["ok"]


def test_settings_merge_keeps_the_rest():
    out = config.merge(config.DEFAULTS, {"whisper": {"language": "es"}})
    assert out["whisper"]["language"] == "es" and out["whisper"]["model"] == config.DEFAULTS["whisper"]["model"]


def test_pill_stays_on_screen():
    pytest.importorskip("tkinter")
    from escriba.ui import clamp

    assert clamp(5000, -40, 276, 44, (0, 0, 1920, 1080)) == (1644, 0)
    assert clamp(-1500, 100, 276, 44, (-1920, 0, 3840, 1080)) == (-1500, 100)  # monitor a la izquierda


@pytest.mark.parametrize("fmt", ["md", "txt"])
def test_edit_note_and_transcript(tmp_path, fmt):
    path = notes.save(notes.render(DATA, SEGS, META, "es", fmt), DATA["title"], META, tmp_path, fmt)
    n = library.read(path)
    body = library.body(n.text)
    assert library.edited(n.text, body, library.transcript(n.text)) == library.edited(n.text, body) == n.text
    said = library.transcript(n.text).replace("empezamos", "empecemos") + "\ny plazos\n[1:02:00] Ana: Adiós"
    assert library.replace(path, library.edited(n.text, body.replace("Migración", "Mudanza") + "\nAñadido", said), n.text)
    new = library.read(path)
    assert new.title == "Mudanza a AWS" and "Añadido" in library.body(new.text)
    assert [s["text"] for s in library.segments(new.text)] == ["Hola: empecemos", "Revisión de costos y plazos", "Adiós"]
    assert library.metadata(new) == library.metadata(n) and new.open_tasks == 2
    assert not library.replace(path, "x", n.text) and library.read(path).text == new.text  # cambió: no se pisa
    assert [p.name for p in tmp_path.iterdir()] == [path.name]


def test_edit_rejects_what_could_not_be_read_back():
    text = notes.render(DATA, SEGS, META, "es")
    for body, said in (("  ", None), ("# T\n\n---\n\n<details>\nx", None), ("# T", "sin minuto"), ("# T", "[00:03] Roy")):
        with pytest.raises(ValueError):
            library.edited(text, body, said)


def test_edited_user_notes_with_headings_reach_redo():
    text = notes.render(DATA, SEGS, {**META, "user_notes": "uno\n## Mío\ndos -- fin"}, "es")
    new = library.edited(text, library.body(text).replace("dos", "tres"))
    assert library.user_notes(new) == "uno\n## Mío\ntres -- fin"
    gone = library.edited(text, "# T\n\n## Resumen\nx")
    assert library.user_notes(gone) == "" and library.segments(gone) == SEGS


def test_edit_keeps_line_endings_and_bom(tmp_path):
    p = tmp_path / "2026-12-18 1030 - T.md"
    p.write_bytes(b"\xef\xbb\xbf# T\r\nuno\r\n")
    n = library.read(p)
    assert library.replace(p, library.edited(n.text, "# T\ndos"), n.text)
    assert p.read_bytes() == b"\xef\xbb\xbf# T\r\ndos\r\n"


def test_scan_rereads_only_what_changed(tmp_path, monkeypatch):
    a = notes.save("# Uno\n", "Uno", META, tmp_path)
    notes.save("# Dos\n", "Dos", META, tmp_path)
    library.scan(tmp_path)
    seen, read = [], library.read
    monkeypatch.setattr(library, "read", lambda p: (seen.append(p), read(p))[1])
    a.write_text("# Cambiada\n", encoding="utf-8")
    assert {n.title for n in library.scan(tmp_path)} == {"Cambiada", "Dos"} and seen == [a]
    a.unlink()
    assert [n.title for n in library.scan(tmp_path)] == ["Dos"]

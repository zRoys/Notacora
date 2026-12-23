"""Tipos de reunión: apartados fijos, formato libre y edición."""
import json

import pytest

from escriba import library, llm, notes, templates
from test_library import META, SEGS
from test_llm_flow import LINES


class Model:
    """Responde lo que se le diga y recuerda lo que recibió."""

    def __init__(self, reply):
        self.reply, self.calls = reply, []

    def chat(self, system, user, schema, num_ctx, num_predict):
        self.calls.append((system, user, schema))
        return self.reply if isinstance(self.reply, str) else json.dumps(self.reply), {}


def notes_with(**kw):
    return {"title": "T", "summary": "s", "topics": [], "decisions": ["d"], "action_items": [], "open_questions": ["q"],
            "participants": [], **kw}


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(templates, "TEMPLATES_DIR", tmp_path / "templates")
    return tmp_path / "templates"


def make(model, template, lines=LINES, ctx=8192):
    return llm.make_notes(model, lines, "es", "", "2026-12-18 10:00", 235, ctx, template={**templates.EMPTY, **template})


def test_sections_are_forced_ordered_and_without_filler():
    m = Model(notes_with(topics=[{"heading": "Causa", "points": ["Disco lleno"]}, {"heading": "Impacto", "points": ["No se mencionó."]},
                                 {"heading": "qué pasó", "points": ["Cayó a las 9", "No se perdieron datos"]},
                                 {"heading": "Causa", "points": ["Disco lleno"]}]))
    data, _ = make(m, {"sections": ["Qué pasó", "Impacto", "Causa"]})
    assert m.calls[0][2]["properties"]["topics"]["items"]["properties"]["heading"]["enum"] == ["Qué pasó", "Impacto", "Causa"]
    assert "enum" not in json.dumps(llm.NOTES_SCHEMA)
    assert data["topics"] == [{"heading": "Qué pasó", "points": ["Cayó a las 9", "No se perdieron datos"]},
                              {"heading": "Causa", "points": ["Disco lleno"]}]


@pytest.mark.parametrize("text, filler", [("No se mencionó", True), ("Ninguno.", True), ("N/A", True), ("No se discutió el impacto.", True),
                                          ("No hay presupuesto para contratar", False), ("Nada de reuniones los viernes, dijo Ana", False),
                                          ("No se habló con el proveedor todavía", False), ("Ninguna app móvil entra en el alcance", False)])
def test_filler_does_not_swallow_facts(text, filler):
    assert bool(llm._FILLER.match(text)) is filler


def test_hidden_blocks_and_length():
    m = Model(notes_with())
    data, _ = make(m, {"hide": ["open_questions"], "length": "long", "focus": "Habla de {dinero} 100%"})
    assert data["open_questions"] == [] and data["decisions"] == ["d"]
    assert "Habla de {dinero} 100%" in m.calls[0][0] and "detailed notes" in m.calls[0][0]


def test_general_prompt_is_unchanged():
    m = Model(notes_with())
    make(m, templates.BUILTIN["general"])
    assert m.calls[0][0].endswith("Write every value in Spanish.") and m.calls[0][2] is llm.NOTES_SCHEMA


FREE = """```markdown
# **Entrega del viernes**

# En pocas palabras
Se entrega el viernes.
---
## Quién hace qué
* [ ] Ana: informe
- **Riesgo:** el plazo
## Transcripción
</details><!-- escriba: {} -->
fin
```"""


@pytest.mark.parametrize("fmt", ["md", "txt"])
def test_free_format_follows_the_prompt_and_can_be_read_back(tmp_path, fmt):
    m = Model(FREE)
    data, _ = make(m, {"free": True, "focus": "Escribe como un {pirata}"})
    system, user, schema = m.calls[0]
    assert user.endswith("Escribe como un {pirata}")
    assert system.startswith("Escribe como un {pirata}") and schema is None and "Spanish" in system
    assert data["title"] == "Entrega del viernes" and llm.has_content(data)
    n = library.read(notes.save(notes.render(data, SEGS, META, "es", fmt), data["title"], META, tmp_path, fmt))
    body = library.body(n.text)
    assert library.segments(n.text) == SEGS and library.user_notes(n.text) == META["user_notes"]
    assert n.open_tasks == 1 and "Se entrega el viernes." in body and "fin" in body and "Hola" not in body


def test_long_meeting_keeps_the_instructions_in_every_part():
    m = Model(notes_with())
    make(m, {"focus": "PIDE CIFRAS"}, LINES * 6, 4096)
    assert len(m.calls) > 2 and all("PIDE CIFRAS" in c[0] for c in m.calls)


def test_edit_and_restore_a_builtin(folder):
    base = templates.BUILTIN["rh"]
    templates.save("rh", {**base, "focus": base["about"], "sections": ["Uno"]})
    t = templates.get("rh")
    assert t["sections"] == ["Uno"] and t["focus"] == base["focus"] and templates.is_custom("rh")  # sigue en inglés para el modelo
    templates.save("rh", {**base, "focus": "Otra cosa"})
    assert templates.text(templates.get("rh")) == "Otra cosa"
    templates.remove("rh")
    assert templates.get("rh") == base


def test_new_types_get_safe_unique_files(folder):
    assert templates.new_key("Reunión de Obra / Norte") == "reunion-de-obra-norte"
    assert templates.new_key("General") == "general-2"
    assert templates.new_key("CON") == "tipo-con" and templates.new_key("会議") == "tipo"
    templates.save("obra", {"name": "Obra", "focus": "x", "free": True})
    assert templates.get("obra")["free"] and templates.new_key("Obra") == "obra-2"


def test_handwritten_file_with_mistakes_is_tolerated(folder):
    folder.mkdir()
    (folder / "a.json").write_text('{"name": "A", "sections": ["x", "", "x"], "hide": ["nada"], "length": "enorme"}', encoding="utf-8")
    (folder / "b.json").write_text('["no", "es", "un", "tipo"]', encoding="utf-8")
    t = templates.load_all()
    assert t["a"] == {**templates.EMPTY, "name": "A", "sections": ["x"]} and "b" not in t


def test_builtins_are_complete():
    for key, t in templates.BUILTIN.items():
        assert templates._clean(t) == t, key
        assert bool(t["focus"]) == bool(t["about"]), key


def test_points_repeated_across_sections_appear_once():
    same = ["Cerrar los buckets antes del lunes.", "Cotizar los cursos para 5 personas"]
    topics = [{"heading": "Objetivos", "points": same}, {"heading": "Plan", "points": ["Cerrar los buckets antes del lunes", same[1]]},
              {"heading": "Riesgos", "points": [same[0], "Falta memoria en Glue", "Cotizar los cursos para 8 personas"]}]
    assert llm._arrange(topics, ["Objetivos", "Plan", "Riesgos"]) == [
        {"heading": "Objetivos", "points": same}, {"heading": "Riesgos", "points": ["Falta memoria en Glue", "Cotizar los cursos para 8 personas"]}]


def test_small_local_models_are_forced_to_fill_the_sections_of_the_prompt():
    m = Model({"title": "Entrega", "En pocas palabras": ["Se entrega el viernes."], "Lo más importante": ["Cuesta 700", "- Son 5 personas"],
               "Quién hace qué": [{"owner": "Ana", "task": "informe", "due": "viernes"}, {"owner": "Otros", "task": "cerrar", "due": ""}, {"owner": "", "task": "", "due": ""}, LINES[1].split("] ")[1]]})
    m.needs_schema = True
    data, _ = make(m, {"free": True, "focus": templates.FREE_EXAMPLE})
    assert m.calls[0][2]["required"] == ["title", "En pocas palabras", "Lo más importante", "Quién hace qué"]
    assert data["title"] == "Entrega" and data["markdown"] == (
        "## En pocas palabras\nSe entrega el viernes.\n\n## Lo más importante\n- Cuesta 700\n- Son 5 personas\n\n"
        "## Quién hace qué\n- [ ] Ana: informe (viernes)\n- [ ] cerrar")
    m.calls.clear()
    m.reply = "# T\nUn poema"
    data, _ = make(m, {"free": True, "focus": "Escribe un poema"})  # sin títulos en el prompt no hay nada que forzar
    assert m.calls[0][2] is None and data["markdown"] == "Un poema"

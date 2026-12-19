from types import SimpleNamespace as S

from escriba import llm, notes
from escriba.detect import match_app
from escriba.detect.linux import parse_source_outputs
from escriba.transcribe import drop_echo, looks_hallucinated

seg = lambda t, lp=-0.3, ns=0.1, cr=1.5: S(text=t, avg_logprob=lp, no_speech_prob=ns, compression_ratio=cr)  # noqa: E731


def test_hallucinations_filtered():
    for t in ["¡Suscríbete!", " Gracias por ver el video.", "Subtítulos realizados por la comunidad de Amara.org",
              "Wundas, wundas, wundas.", "Thank you."]:
        assert looks_hallucinated(seg(t)), t
    assert looks_hallucinated(seg("algo", lp=-1.3))
    for t in ["Roberto pedirá la cotización esta semana.", "Gracias a todos por venir, nos vemos el lunes."]:
        assert not looks_hallucinated(seg(t)), t


def test_drop_echo_removes_mic_duplicates():
    segs = [{"start": 0.5, "who": "Otros", "text": "Hoy revisamos la migración a AWS."},
            {"start": 1.0, "who": "Yo", "text": "hoy revisamos la migración a aws"},
            {"start": 6.0, "who": "Yo", "text": "Ya tengo listo el pipeline."}]
    out = drop_echo(segs, "Yo", "Otros")
    assert [s["text"] for s in out] == ["Hoy revisamos la migración a AWS.", "Ya tengo listo el pipeline."]


def test_match_app():
    cfg = {"apps": {"Teams": ["MSTeams_", "ms-teams"]}, "browser_apps": {"Web": ["chrome"]}, "detect_browsers": False}
    assert match_app(["MSTeams_8wekyb3d8bbwe"], cfg) == "Teams"
    assert match_app([r"C:\Program Files\Google\Chrome\Application\chrome.exe"], cfg) is None
    assert match_app([r"C:\...\chrome.exe"], {**cfg, "detect_browsers": True}) == "Web"


def test_pactl_parser():
    text = '''Source Output #12
\tDriver: protocol-native.c
\tCorked: no
\tProperties:
\t\tmedia.name = "RecordStream"
\t\tapplication.name = "Zoom"
\t\tapplication.process.id = "4242"
\t\tapplication.process.binary = "zoom"

Source Output #13
\tCorked: yes
\tProperties:
\t\tapplication.process.binary = "firefox"
'''
    items = parse_source_outputs(text)
    assert len(items) == 2
    assert items[0]["props"]["application.process.binary"] == "zoom" and not items[0]["corked"]
    assert items[1]["corked"]


def test_split_chunks_respects_budget():
    lines = [f"[00:{i:02d}] Otros: " + "palabra " * 20 for i in range(50)]
    chunks = llm.split_chunks(lines, 1000)
    assert len(chunks) > 1 and all(len(c) <= 1000 for c in chunks)
    assert "\n".join(chunks).count("Otros:") == 50


def test_clean_notes_tolerates_bad_output():
    out = llm.clean_notes({"title": '"Plan Q1"', "topics": [{"heading": "AWS", "points": ["a", ""]}, "x"],
                           "action_items": ["Enviar reporte", {"task": "Cotizar", "owner": "Martín"}],
                           "participants": ["Ana", "Ana", "Otros", "Yo"]}, "Yo", "Otros")
    assert out["title"] == "Plan Q1"
    assert out["topics"] == [{"heading": "AWS", "points": ["a"]}]
    assert out["action_items"][0] == {"task": "Enviar reporte", "owner": "", "due": ""}
    assert out["action_items"][1]["owner"] == "Martín"
    assert out["participants"] == ["Ana"]
    out2 = llm.clean_notes({"action_items": [{"task": "x", "owner": "Otros", "due": ""}]}, "Yo", "Otros")
    assert out2["action_items"][0]["owner"] == ""


def test_render_markdown_notion_style(tmp_path):
    data = {"title": "Migración a AWS", "summary": "Se eligió Athena.",
            "topics": [{"heading": "Costos", "points": ["Redshift 2500 USD/mes"]}],
            "decisions": ["Usar Athena"], "action_items": [{"task": "Cotizar cursos", "owner": "Martín", "due": "viernes"}],
            "open_questions": ["¿Más gente?"], "participants": ["Laura", "Martín"]}
    segs = [{"start": 3, "who": "Yo", "text": "Hola"}]
    meta = {"app": "Teams", "start": "2026-12-18T10:30:00", "duration": 1520}
    md = notes.render(data, segs, meta, "es", "md")
    for part in ["# Migración a AWS", "- **Participantes:** Laura, Martín", "## Resumen", "### Costos",
                 "## Decisiones", "- [ ] **Martín**: Cotizar cursos (fecha: viernes)", "## Preguntas abiertas",
                 "<details>", "**[00:03] Yo:** Hola"]:
        assert part in md, part
    txt = notes.render(data, segs, meta, "es", "txt")
    assert "<details>" not in txt and "[00:03] Yo: Hola" in txt
    p = notes.save(md, 'Migración: "AWS"?', meta, tmp_path)
    assert p.name == "2026-12-18 1030 - Migración AWS.md"
    assert notes.save(md, 'Migración: "AWS"?', meta, tmp_path).name.endswith("(2).md")


def test_auto_detect_default_and_mode_command(capsys):
    import argparse
    from escriba import config
    from escriba.__main__ import cmd_mode
    assert config.load()["auto_detect"] is True
    cmd_mode(argparse.Namespace(mode="manual"))
    assert config.load()["auto_detect"] is False
    assert "manual" in capsys.readouterr().out
    cmd_mode(argparse.Namespace(mode="auto"))
    assert config.load()["auto_detect"] is True

"""Tipos de reunión: cómo se organiza el resumen de cada una.

Cada tipo es un diccionario:
  name      nombre en los menús
  focus     instrucciones para el modelo
  about     lo mismo en español, para enseñarlo en el editor (solo en los incluidos)
  sections  apartados fijos; vacío = un apartado por cada tema que se habló
  hide      bloques que no se quieren: "decisions", "action_items", "open_questions"
  length    "short", "normal" o "long"
  free      True = formato libre: `focus` es el prompt completo y el modelo escribe la nota como él diga

Los del usuario, y los incluidos que haya modificado, están en la carpeta `templates` de los datos de
Notacora: un JSON por tipo. Solo `name` es obligatorio.
"""
from __future__ import annotations

import json
import os
import re
import unicodedata

from .config import DATA_DIR, get_logger

log = get_logger("templates")
TEMPLATES_DIR = DATA_DIR / "templates"
DEFAULT = "general"
BLOCKS = {"decisions": "Decisiones", "action_items": "Pendientes", "open_questions": "Preguntas abiertas"}
LENGTHS = {"short": "Breve", "normal": "Normal", "long": "Detallado"}
MAX_FOCUS = 4000  # caracteres: más quitaría sitio a la transcripción en los modelos pequeños
MAX_SECTIONS = 10
EMPTY = {"name": "", "focus": "", "about": "", "sections": [], "hide": [], "length": "normal", "free": False}

FREE_EXAMPLE = """Eres un asistente experto en actas de reuniones. Escribe el resumen así:

## En pocas palabras
Tres frases como máximo, para alguien que no asistió.

## Lo más importante
- Entre 3 y 6 puntos, con cifras y nombres.

## Quién hace qué
- [ ] Persona: tarea (fecha)

Usa un tono cercano y directo."""


def _t(name: str, about: str = "", focus: str = "", sections: tuple = (), **kw) -> dict:
    return {**EMPTY, "name": name, "about": about, "focus": focus, "sections": list(sections), **kw}


# "focus" va en inglés, como el resto del prompt: los modelos pequeños lo siguen mejor.
BUILTIN: dict[str, dict] = {
    "general": _t("General"),
    "seguimiento": _t(
        "Seguimiento / daily",
        "Un apartado por persona o frente de trabajo: qué se hizo, qué sigue y qué está bloqueado. Incluye todos los bloqueos.",
        "This is a status meeting. Prefer one topic per person or workstream, with what was done, "
        "what is next and what is blocked. Report every blocker."),
    "planificacion": _t(
        "Planificación de tareas",
        "Reunión para planificar trabajo. Fíjate en los objetivos, las prioridades y su orden, las estimaciones, las "
        "dependencias y los riesgos. Cada tarea asignada va en pendientes, con responsable y fecha si se dijeron.",
        "This is a planning meeting. Focus on goals, priorities and their order, estimates, dependencies and risks. "
        "Every task assigned goes in action_items, with its owner and date if they were said.",
        ("Objetivos", "Prioridades", "Plan de trabajo", "Riesgos y dependencias")),
    "proyecto": _t(
        "Inicio de proyecto",
        "Arranque de un proyecto. Fíjate en para qué se hace, qué entra y qué no, quién se encarga de cada cosa, las fechas y los riesgos.",
        "This is a project kickoff. Focus on the purpose, what is in and out of scope, who is responsible for what, "
        "milestones with dates, and risks.",
        ("Objetivo y alcance", "Equipo y responsabilidades", "Calendario", "Riesgos")),
    "uno-a-uno": _t(
        "Uno a uno",
        "Reunión entre dos personas. Fíjate en los comentarios que se dan, las preocupaciones, las metas, la carrera y los "
        "compromisos de cada una.",
        "This is a one-on-one meeting. Focus on feedback given in each direction, concerns, goals, "
        "career topics and the commitments each person made."),
    "rh": _t(
        "Recursos humanos",
        "Reunión de recursos humanos. Usa un tono neutral y respetuoso, indica quién dijo cada cosa y no juzgues ni supongas "
        "nada. Fíjate en el motivo, lo que plantea cada parte, los acuerdos y las fechas de seguimiento.",
        "This is a human resources meeting. Use neutral, respectful wording, attribute each statement to who said it, and "
        "never judge, diagnose or speculate. Focus on the reason for the meeting, what each side raised, the agreements "
        "and support offered, and follow-up dates.",
        ("Motivo de la reunión", "Temas planteados", "Acuerdos y apoyo", "Seguimiento")),
    "entrevista": _t(
        "Entrevista",
        "Fíjate en la experiencia de la persona, los ejemplos concretos, la respuesta a cada pregunta y los siguientes pasos. "
        "No juzgues ni recomiendes, salvo que alguien lo hiciera en voz alta.",
        "This is an interview. Focus on the candidate's or interviewee's experience, concrete examples, "
        "answers to each question and next steps. Do not judge or recommend unless someone did so aloud."),
    "cliente": _t(
        "Cliente / ventas",
        "Fíjate en las necesidades del cliente, sus problemas y objeciones, el presupuesto, los plazos, quién decide y los "
        "siguientes pasos acordados.",
        "This is a meeting with a client. Focus on the client's needs, problems and objections, budget, "
        "deadlines, who decides, and the agreed next steps."),
    "ideas": _t(
        "Lluvia de ideas",
        "Recoge todas las ideas, también las descartadas, con quién las propuso y sus ventajas y pegas. No conviertas una idea "
        "en decisión si no se acordó.",
        "This is a brainstorming session. Capture every idea, including the discarded ones, with who proposed it and the "
        "pros and cons mentioned. Do not turn an idea into a decision unless it was agreed.",
        ("Problema u objetivo", "Ideas propuestas", "Ideas con más apoyo", "Ideas descartadas")),
    "retrospectiva": _t(
        "Retrospectiva",
        "Fíjate en lo que salió bien, lo que salió mal con sus causas y las mejoras acordadas. Habla de hechos, no de culpables.",
        "This is a retrospective. Focus on what went well, what went wrong with its causes, and the agreed improvements. "
        "Describe facts, do not blame people.",
        ("Qué salió bien", "Qué salió mal", "Mejoras acordadas")),
    "incidente": _t(
        "Soporte / incidente",
        "Reunión sobre un problema. Fíjate en qué pasó y a qué hora, a quién afectó, la causa (si no está confirmada, dilo), "
        "la solución y cómo evitar que se repita.",
        "This meeting is about a problem or incident. Focus on what happened and when, who was affected, the cause (say so "
        "if it is not confirmed), the fix, and how to prevent it from happening again.",
        ("Qué pasó", "Impacto", "Causa", "Solución y prevención")),
    "direccion": _t(
        "Dirección / comité",
        "Resumen para directivos. Fíjate en los resultados con cifras, las decisiones con su motivo, el dinero y los riesgos. "
        "Deja fuera los detalles operativos.",
        "This is a leadership or committee meeting. Focus on results with figures, decisions with their reasons, money "
        "and risks. Leave out operational detail.",
        ("Resultados", "Asuntos tratados", "Presupuesto", "Riesgos")),
    "clase": _t(
        "Clase / presentación",
        "Fíjate en los conceptos explicados, las definiciones, los ejemplos, las preguntas con sus respuestas y las tareas con "
        "su fecha de entrega.",
        "This is a class or presentation. Focus on the concepts explained, definitions, examples, questions "
        "with their answers, and any assignments with their due dates."),
}


def _clean(data: dict) -> dict:
    """Acepta un tipo escrito a mano aunque falten campos o sobren; sin nombre no vale."""
    name = str(data["name"]).strip()
    if not name:
        raise ValueError("sin nombre")
    listed = lambda key: [str(x).strip() for x in data.get(key) or [] if str(x).strip()]  # noqa: E731
    return {"name": name, "focus": str(data.get("focus") or "").strip()[:MAX_FOCUS], "about": str(data.get("about") or ""),
            "sections": list(dict.fromkeys(listed("sections")))[:MAX_SECTIONS],
            "hide": [b for b in listed("hide") if b in BLOCKS],
            "length": data.get("length") if data.get("length") in LENGTHS else "normal", "free": data.get("free") is True}


def load_all() -> dict[str, dict]:
    """Los incluidos más los del usuario (que pueden reemplazar a uno incluido)."""
    out = dict(BUILTIN)
    for p in sorted(TEMPLATES_DIR.glob("*.json")) if TEMPLATES_DIR.is_dir() else []:
        try:
            out[p.stem] = _clean(json.loads(p.read_text(encoding="utf-8-sig")))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            log.warning("Plantilla ignorada (JSON inválido o sin \"name\"): %s", p)
    return out


def get(key: str | None) -> dict:
    return load_all().get(key or DEFAULT, BUILTIN[DEFAULT])


def text(template: dict) -> str:
    """Las instrucciones tal como se enseñan en el editor."""
    return template["about"] or template["focus"]


def is_custom(key: str) -> bool:
    return (TEMPLATES_DIR / f"{key}.json").exists()


def new_key(name: str) -> str:
    """Nombre de archivo a partir del nombre visible, sin pisar otro tipo."""
    plain = unicodedata.normalize("NFKD", name.lower()).encode("ascii", "ignore").decode()
    base = re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:40] or "tipo"
    if re.fullmatch(r"con|prn|aux|nul|(com|lpt)\d", base):  # nombres reservados en Windows
        base = f"tipo-{base}"
    key, n, taken = base, 2, load_all()
    while key in taken or is_custom(key):
        key, n = f"{base}-{n}", n + 1
    return key


def save(key: str, data: dict) -> None:
    """Guarda un tipo. Si las instrucciones de uno incluido no cambiaron, conserva su versión en inglés."""
    data = _clean(data)
    base = BUILTIN.get(key)
    if base and not data["free"] and data["focus"] == base["about"]:
        data.update(focus=base["focus"], about=base["about"])
    else:
        data["about"] = ""
    TEMPLATES_DIR.mkdir(parents=True, exist_ok=True)
    tmp = TEMPLATES_DIR / f"{key}.tmp"
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, TEMPLATES_DIR / f"{key}.json")


def remove(key: str) -> None:
    """Borra uno propio o devuelve uno incluido a su versión original."""
    (TEMPLATES_DIR / f"{key}.json").unlink(missing_ok=True)

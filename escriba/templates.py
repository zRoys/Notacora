"""Tipos de reunión: cada uno le dice al LLM en qué fijarse.

Además de los incluidos se pueden añadir propios: un JSON por tipo en la carpeta
`templates` de los datos de Escriba, con {"name": "...", "focus": "..."}.
"""
from __future__ import annotations

import json

from .config import DATA_DIR, get_logger

log = get_logger("templates")
TEMPLATES_DIR = DATA_DIR / "templates"
DEFAULT = "general"

# "focus" va en inglés, como el resto del prompt: los modelos pequeños lo siguen mejor.
BUILTIN: dict[str, dict] = {
    "general": {"name": "General", "focus": ""},
    "seguimiento": {"name": "Seguimiento / daily", "focus":
                    "This is a status meeting. Prefer one topic per person or workstream, with what was done, "
                    "what is next and what is blocked. Report every blocker."},
    "uno-a-uno": {"name": "Uno a uno", "focus":
                  "This is a one-on-one meeting. Focus on feedback given in each direction, concerns, goals, "
                  "career topics and the commitments each person made."},
    "cliente": {"name": "Cliente / ventas", "focus":
                "This is a meeting with a client. Focus on the client's needs, problems and objections, budget, "
                "deadlines, who decides, and the agreed next steps."},
    "entrevista": {"name": "Entrevista", "focus":
                   "This is an interview. Focus on the candidate's or interviewee's experience, concrete examples, "
                   "answers to each question and next steps. Do not judge or recommend unless someone did so aloud."},
    "clase": {"name": "Clase / presentación", "focus":
              "This is a class or presentation. Focus on the concepts explained, definitions, examples, questions "
              "with their answers, and any assignments with their due dates."},
}


def load_all() -> dict[str, dict]:
    """Los incluidos más los del usuario (que pueden reemplazar a uno incluido)."""
    out = dict(BUILTIN)
    for p in sorted(TEMPLATES_DIR.glob("*.json")) if TEMPLATES_DIR.is_dir() else []:
        try:
            data = json.loads(p.read_text(encoding="utf-8-sig"))
            out[p.stem] = {"name": str(data["name"]), "focus": str(data.get("focus", ""))}
        except (OSError, ValueError, KeyError, TypeError):
            log.warning("Plantilla ignorada (JSON inválido o sin \"name\"): %s", p)
    return out


def focus(key: str | None) -> str:
    return load_all().get(key or DEFAULT, BUILTIN[DEFAULT])["focus"]

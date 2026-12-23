"""Convierte las notas estructuradas en un .md (o .txt) y lo guarda."""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

HEADINGS = {
    "es": {"summary": "Resumen", "decisions": "Decisiones", "actions": "Pendientes", "questions": "Preguntas abiertas",
           "transcript": "Transcripción", "date": "Fecha", "duration": "Duración", "app": "App",
           "people": "Participantes", "untitled": "Reunión", "due": "fecha", "mine": "Mis apuntes"},
    "en": {"summary": "Summary", "decisions": "Decisions", "actions": "Action items", "questions": "Open questions",
           "transcript": "Transcript", "date": "Date", "duration": "Duration", "app": "App",
           "people": "Participants", "untitled": "Meeting", "due": "due", "mine": "My notes"},
}


# Comentario invisible al final del .md: permite rehacer el resumen desde la propia nota.
META_RE = re.compile(r"^<!-- escriba: (\{.*\}) -->\n?", re.M)


def meta_comment(info: dict) -> str:
    packed = json.dumps(info, ensure_ascii=False).replace("--", "\\u002d\\u002d")
    return f"<!-- escriba: {packed} -->"


def fmt_ts(sec: float) -> str:
    sec = int(sec)
    h, m, s = sec // 3600, sec % 3600 // 60, sec % 60
    return f"{h:d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def clean_markdown(text: str) -> tuple[str, str]:
    """(título, cuerpo) de una nota que el modelo escribió a su manera, sin nada que confunda al releerla."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    text = re.sub(r"<!--.*?-->|</?(?:details|summary)[^>]*>", "", text, flags=re.S).strip()
    if m := re.fullmatch(r"```\w*\n(.*?)\n?```", text, re.S):
        text = m[1].strip()
    reserved = {h[k].lower() for h in HEADINGS.values() for k in ("transcript", "mine")}
    title, rows = "", []
    for ln in text.split("\n"):
        ln = ln.rstrip()
        if re.fullmatch(r"\s*([-*_])(\s*\1){2,}", ln):  # una raya separa la transcripción
            continue
        if m := re.match(r"(#+)\s+(.*)", ln):
            name = m[2].replace("**", "").strip(" #")
            if not title and not any(rows):
                title = name
                continue
            ln = f"{'##' if len(m[1]) <= 2 and name.lower().strip(':') not in reserved else '###'} {name}"
        ln = re.sub(r"^\s*[*•+-]\s+", "- ", ln)
        ln = re.sub(r"^(?:- )?\[( ?|x|X)\]\s*", lambda m: f"- [{m[1].strip().lower() or ' '}] ", ln)
        if ln or (rows and rows[-1]):
            rows.append(ln)
    return title.strip("\"'“”"), "\n".join(rows).strip()


def safe_filename(title: str) -> str:
    title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", title).strip().strip(".")
    return re.sub(r"\s+", " ", title)[:80]


def fallback_title(segments: list[dict], lang: str) -> str:
    """Si el LLM falla: primeras palabras con contenido de la reunión."""
    words = " ".join(s["text"] for s in segments[:6]).split()
    return " ".join(words[:7]).strip(" ,.") or HEADINGS.get(lang, HEADINGS["en"])["untitled"]


def _action_line(a: dict, h: dict, md: bool) -> str:
    owner = f"**{a['owner']}**: " if md and a["owner"] else (f"{a['owner']}: " if a["owner"] else "")
    due = f" ({h['due']}: {a['due']})" if a["due"] else ""
    return f"- [ ] {owner}{a['task']}{due}" if md else f"[ ] {owner}{a['task']}{due}"


def render(notes: dict, segments: list[dict], meta: dict, lang: str, fmt: str = "md") -> str:
    h = HEADINGS.get(lang, HEADINGS["en"])
    md = fmt == "md"
    start = dt.datetime.fromisoformat(meta["start"])
    title = notes["title"]
    props = [(h["date"], f"{start:%Y-%m-%d %H:%M}"), (h["duration"], fmt_ts(meta["duration"])), (h["app"], meta["app"])]
    if notes.get("participants"):
        props.append((h["people"], ", ".join(notes["participants"])))

    L: list[str] = []
    sec = (lambda t: L.extend([f"## {t}", ""])) if md else (lambda t: L.extend([t.upper(), "-" * len(t), ""]))
    if md:
        L += [f"# {title}", ""] + [f"- **{k}:** {v}" for k, v in props] + [""]
    else:
        L += [title, "=" * len(title), ""] + [f"{k}: {v}" for k, v in props] + [""]

    if meta.get("user_notes"):  # lo que escribió el usuario, tal cual
        sec(h["mine"])
        L += [meta["user_notes"], ""]
    if notes.get("markdown"):  # formato libre
        if md and notes["markdown"].startswith("## "):
            L += [notes["markdown"], ""]
        else:
            sec(h["summary"])
            L += [notes["markdown"] if md else re.sub(r"^#+ (.*)$", r"\1:", notes["markdown"], flags=re.M).replace("**", ""), ""]
    if notes.get("summary") or notes.get("topics"):
        sec(h["summary"])
        if notes.get("summary"):
            L += [notes["summary"], ""]
        for t in notes.get("topics", []):
            L += [f"### {t['heading']}" if md else f"{t['heading']}:"]
            L += [f"- {p}" for p in t["points"]] + [""]
    if notes.get("decisions"):
        sec(h["decisions"])
        L += [f"- {d}" for d in notes["decisions"]] + [""]
    if notes.get("action_items"):
        sec(h["actions"])
        L += [_action_line(a, h, md) for a in notes["action_items"]] + [""]
    if notes.get("open_questions"):
        sec(h["questions"])
        L += [f"- {q}" for q in notes["open_questions"]] + [""]

    if md:  # transcripción plegable, como un "toggle"
        L += ["---", "", f"<details>", f"<summary><b>{h['transcript']}</b></summary>", ""]
        L += [f"**[{fmt_ts(s['start'])}] {s['who']}:** {s['text']}  " for s in segments]
        L += ["", "</details>"]
        info = {k: meta[k] for k in ("start", "duration", "app", "template", "me") if meta.get(k)}
        if re.search(r"^## ", meta.get("user_notes") or "", re.M):  # un título suyo cortaría la sección al releerla
            info["user_notes"] = meta["user_notes"]
        L += ["", meta_comment({**info, "lang": lang})]
    else:
        sec(h["transcript"])
        L += [f"[{fmt_ts(s['start'])}] {s['who']}: {s['text']}" for s in segments]
    return "\n".join(L) + "\n"


def save(text: str, title: str, meta: dict, notes_dir: Path, fmt: str = "md") -> Path:
    start = dt.datetime.fromisoformat(meta["start"])
    ext = "txt" if fmt == "txt" else "md"
    stem = f"{start:%Y-%m-%d %H%M} - {safe_filename(title) or 'Reunion'}"
    notes_dir.mkdir(parents=True, exist_ok=True)
    path, n = notes_dir / f"{stem}.{ext}", 2
    while path.exists():
        path, n = notes_dir / f"{stem} ({n}).{ext}", n + 1
    path.write_text(text, encoding="utf-8")
    return path

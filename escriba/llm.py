"""Notas de reunión con un LLM local (Ollama): prompt, esquema, troceado y
gestión del servidor (se enciende al procesar y se apaga al terminar)."""
from __future__ import annotations

import copy
import difflib
import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .config import IS_WIN, get_logger
from .notes import clean_markdown

log = get_logger("llm")
NO_WINDOW = 0x08000000 if IS_WIN else 0

LANG_NAMES = {
    "es": "Spanish", "en": "English", "pt": "Portuguese", "fr": "French", "de": "German",
    "it": "Italian", "ca": "Catalan", "nl": "Dutch", "pl": "Polish", "ja": "Japanese",
    "zh": "Chinese", "ko": "Korean", "ru": "Russian", "tr": "Turkish",
}
SPEAKER_LABELS = {"es": ("Yo", "Otros"), "en": ("Me", "Others"), "pt": ("Eu", "Outros"),
                  "fr": ("Moi", "Autres"), "de": ("Ich", "Andere"), "it": ("Io", "Altri")}

# Esquema JSON: Ollama obliga al modelo a respetarlo (clave con modelos pequeños).
NOTES_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "summary": {"type": "string"},
        "topics": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"heading": {"type": "string"},
                               "points": {"type": "array", "items": {"type": "string"}}},
                "required": ["heading", "points"],
            },
        },
        "decisions": {"type": "array", "items": {"type": "string"}},
        "action_items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"task": {"type": "string"}, "owner": {"type": "string"},
                               "due": {"type": "string"}},
                "required": ["task", "owner", "due"],
            },
        },
        "open_questions": {"type": "array", "items": {"type": "string"}},
        "participants": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["title", "summary", "topics", "decisions", "action_items", "open_questions", "participants"],
}

# El prompt va en inglés (los modelos pequeños siguen mejor las instrucciones
# en inglés) y pide escribir el contenido en el idioma de la reunión.
SYSTEM_PROMPT = """You are an expert meeting note-taker. You turn raw speech-to-text transcripts into clear, accurate, well-organized meeting notes, the way an excellent executive assistant would.

The transcript comes from automatic speech recognition: it contains recognition errors, filler words and missing punctuation. Speaker labels: "{me}" is the person who recorded the meeting; "{others}" means any of the other participants (several different people may share that label). When people are named in the conversation, refer to them by name.

How to write the notes:
1. Accuracy first. Use only information present in the {source}. Never invent names, numbers, dates, owners or decisions. If something is unclear, leave it out.
2. Ignore greetings, small talk, filler, repetitions and audio problems ("can you hear me?").
3. Fix obvious recognition errors using context (product names, technical terms).
4. Group the discussion into topics, in the order they came up. Each topic has a short "heading" (2-6 words) and 1-5 concise "points" with the concrete content: facts, figures, reasons and conclusions. Merge related points instead of repeating them.
5. "decisions": only what was explicitly agreed or decided.
6. "action_items": only concrete commitments to do something, from every speaker and especially from "{me}". Commitments are often indirect ("I can have it ready by...", "I'll send...", "leave it to me", "I'll take care of it"). "owner" is the person who will do it: when someone is asked by name to do something and accepts, that person is the owner; when "{me}" says "I will...", the owner is "{me}"; use "" if unknown. "due" is the deadline exactly as said, even if it comes in the reply (e.g. "by Friday"), or "".
7. "open_questions": questions or issues left unresolved, including topics explicitly postponed to a later meeting.
8. "participants": first names of real people who are greeted, addressed or mentioned as taking part. Never write the labels "{me}" or "{others}". Empty list if no names are used.
9. "title": specific and descriptive, 3-8 words, naming the main subject. Never just "Meeting" or a date.
10. "summary": one or two sentences with the essence and the outcome of the meeting.
11. Be concise: the notes must be much shorter than the transcript. Use empty lists when there is nothing to report.
12. Write every value in {language}."""

USER_PROMPT = "Meeting date: {date}. Duration: {duration}.\n\nTranscript:\n{transcript}"
USER_PROMPT_REDUCE = ("Meeting date: {date}. Duration: {duration}.\n\nThe meeting was long, so these are "
                      "notes extracted from its consecutive parts, in order:\n\n{transcript}")

MAP_PROMPT = """You are an expert meeting note-taker. Extract the important content from one part of a longer meeting transcript (speech-to-text, it may contain errors). Labels: "{me}" is the person who recorded the meeting; "{others}" are the other participants.

Write concise bullet points in {language} covering: topics discussed with their key facts and figures, decisions, commitments (who will do what, by when) and open questions. Use only information in the text and skip small talk. Output only the bullet points."""

USER_NOTES_PROMPT = """

Notes typed by "{me}" during the meeting. They show what matters most to "{me}": when the {source} mentions one of these points, make sure it is covered. If the {source} says nothing about a point, leave it out of the notes entirely: it is already saved separately. Never guess its status or details.
{notes}"""
FREE_PROMPT = """{instructions}

---
Context you must respect:
- The {source} comes from automatic speech recognition and contains errors. "{me}" is the person who recorded the meeting; "{others}" means any of the other participants. When people are named, refer to them by name.
- Use only information present in the {source}. Never invent names, numbers, dates or decisions, and leave out any part of the format for which there is no information.
- {output}
- Write in {language}, unless the instructions above ask for another language."""

# Los modelos pequeños hacen más caso a lo último que leen: el formato se repite tras la transcripción.
FREE_REMINDER = """

---
Now write the notes in {language}, with a specific title. Follow this format exactly, replacing its descriptions with the real content of the meeting:

{instructions}"""

FREE_MARKDOWN = ('Reply only with the notes in Markdown. The first line is "# " and a specific title of 3-8 words. Use "## " for '
                 'sections, "- " for lists and "- [ ] " for tasks. No tables, no code blocks, no comments about your work.')
FREE_JSON = ('Reply in JSON: "title" is a specific title of 3-8 words; every other key is one section of the format, with its content '
             "as a list of lines. Never copy sentences of the transcript: rewrite them. "
             "In a section of tasks, list only concrete commitments (\"I will...\", \"I can have it by...\", \"leave it to me\"): \"task\" "
             "starts with a verb, \"owner\" is who will do it and \"due\" the deadline as said, or \"\". Use an empty list when nothing was said about a section.")

LENGTH_RULES = {
    "short": "Be very brief: at most 2 points per topic, one line each, only what someone absent must know.",
    "long": "Write detailed notes instead of short ones: up to 10 points per topic, with the reasons, figures, examples and "
            "differing opinions that were mentioned. The limits of 1-5 points and of brevity above do not apply.",
}
BLOCK_EMPTY = 'Always return an empty list for "{}": the user does not want it.'
MAX_USER_NOTES = 2500  # caracteres que se pasan al modelo (en la nota se guardan completas)

CHARS_PER_TOKEN = 3.2  # estimación conservadora para español/inglés
RESERVED_TOKENS = 2200  # prompt del sistema + respuesta


# ----------------------------------------------------------- Servidor Ollama ---
def find_binary(cfg_llm: dict) -> str | None:
    if cfg_llm.get("binary") and Path(cfg_llm["binary"]).exists():
        return cfg_llm["binary"]
    found = shutil.which("ollama")
    if found:
        return found
    candidates = []
    if IS_WIN:
        candidates.append(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe")
    else:
        candidates += [Path("/usr/local/bin/ollama"), Path("/usr/bin/ollama")]
    return next((str(p) for p in candidates if p.exists()), None)


class Ollama:
    needs_schema = True  # los modelos pequeños no respetan un formato pedido solo con palabras

    def __init__(self, cfg_llm: dict):
        self.cfg = cfg_llm
        self.url = cfg_llm["url"].rstrip("/")
        self._proc: subprocess.Popen | None = None
        # Un proxy del sistema recibiría la transcripción aunque el servidor esté en este mismo equipo.
        local = urllib.parse.urlsplit(self.url).hostname in ("127.0.0.1", "localhost", "::1")
        handlers = [urllib.request.ProxyHandler({})] if local else []
        self._open = urllib.request.build_opener(*handlers).open

    # --- ciclo de vida
    def is_up(self) -> bool:
        try:
            with self._open(self.url + "/api/version", timeout=2):
                return True
        except Exception:  # noqa: BLE001
            return False

    def start(self, timeout: int = 60) -> None:
        """Enciende el servidor solo si no estaba corriendo (y recuerda que lo encendimos)."""
        if self.is_up():
            return
        mode = self.cfg.get("mode", "native")
        env = dict(os.environ)
        if mode == "wsl":
            cmd = ["wsl.exe", "-d", self.cfg.get("wsl_distro", "Ubuntu"), "--", "ollama", "serve"]
        else:
            binary = find_binary(self.cfg)
            if not binary:
                raise RuntimeError("No se encontró Ollama. Ejecuta: python -m escriba setup")
            cmd = [binary, "serve"]
            env["OLLAMA_HOST"] = self.url.split("://", 1)[-1]
            if self.cfg.get("models_dir"):
                env["OLLAMA_MODELS"] = self.cfg["models_dir"]
        log.info("Encendiendo Ollama: %s", " ".join(cmd))
        self._proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                      stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, env=env)
        deadline = time.time() + timeout
        while time.time() < deadline:
            time.sleep(0.5)
            if self.is_up():
                return
            if self._proc.poll() is not None:
                break
        self.stop()
        raise RuntimeError("Ollama no arrancó")

    def stop(self) -> None:
        """Apaga el servidor solo si lo encendimos nosotros. Nunca lanza excepción."""
        if self._proc is None:
            return
        log.info("Apagando Ollama")
        try:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self._proc.kill()
        except Exception:  # noqa: BLE001
            log.exception("No se pudo apagar Ollama")
        self._proc = None

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.stop()

    # --- API
    def _post(self, path: str, body: dict, timeout: int = 1800) -> dict:
        req = urllib.request.Request(self.url + path, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        with self._open(req, timeout=timeout) as r:
            return json.loads(r.read())

    def installed(self) -> dict[str, int]:
        """{modelo: bytes}"""
        with self._open(self.url + "/api/tags", timeout=5) as r:
            return {m["name"]: m.get("size", 0) for m in json.loads(r.read()).get("models", [])}

    def can_think(self, model: str) -> bool:
        """¿Razona antes de responder? gpt-oss no permite apagarlo."""
        try:
            return not model.startswith("gpt-oss") and "thinking" in self._post("/api/show", {"model": model}, 10).get("capabilities", [])
        except Exception:  # noqa: BLE001  (versiones antiguas no lo dicen)
            return False

    def has_model(self, model: str) -> bool:
        try:
            names = self.installed()
        except Exception:  # noqa: BLE001
            return False
        return model in names or (":" not in model and f"{model}:latest" in names)

    def pull(self, model: str, progress=None) -> None:
        req = urllib.request.Request(self.url + "/api/pull", data=json.dumps({"model": model}).encode(),
                                     headers={"Content-Type": "application/json"})
        with self._open(req, timeout=7200) as r:
            for line in r:
                if not line.strip():
                    continue
                ev = json.loads(line)
                if "error" in ev:
                    raise RuntimeError(ev["error"])
                if progress:
                    progress(ev)

    def chat(self, system: str, user: str, schema: dict | None, num_ctx: int,
             num_predict: int, options: dict | None = None, keep_alive: int | str = 0) -> tuple[str, dict]:
        model = self.cfg["model"]
        body = {
            "model": model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "stream": False,
            "keep_alive": keep_alive,  # 0 = descarga el modelo de la memoria en cuanto responde
            "options": {"temperature": 0.2, "num_ctx": num_ctx, "num_predict": num_predict,
                        **(self.cfg.get("options") or {}), **(options or {})},
        }
        if schema is not None:
            body["format"] = schema
        if model.split(":")[0].startswith("qwen3") or (self.cfg.get("thinks") or {}).get(model):
            body["think"] = False  # sin "razonamiento" visible: más rápido
        r = self._post("/api/chat", body)
        stats = {k: r.get(k, 0) for k in ("prompt_eval_count", "prompt_eval_duration", "eval_count",
                                          "eval_duration", "load_duration", "total_duration")}
        return r["message"]["content"], stats


# ------------------------------------------------------------------- Notas ---
def _labels(lang: str, user_name: str) -> tuple[str, str]:
    me, others = SPEAKER_LABELS.get(lang, SPEAKER_LABELS["en"])
    return (user_name or me), others


def _fmt_duration(sec: float) -> str:
    sec = int(sec)
    h, m = sec // 3600, sec % 3600 // 60
    return f"{h} h {m} min" if h else f"{max(m, 1)} min"


def split_chunks(lines: list[str], max_chars: int) -> list[str]:
    chunks, cur, size = [], [], 0
    for ln in lines:
        if cur and size + len(ln) > max_chars:
            chunks.append("\n".join(cur))
            cur, size = [], 0
        cur.append(ln[:max_chars])
        size += len(ln) + 1
    if cur:
        chunks.append("\n".join(cur))
    return chunks


def empty_notes() -> dict:
    return {"title": "", "summary": "", "topics": [], "decisions": [], "action_items": [],
            "open_questions": [], "participants": []}


def clean_notes(data: dict, me: str = "", others: str = "") -> dict:
    """Normaliza lo que devuelva el modelo (los pequeños a veces se salen del molde).
    Las etiquetas genéricas ("Otros") no son personas: no cuentan como participante ni responsable."""
    out = empty_notes()
    generic = {x.lower() for x in (others, "others", "otros", "speaker", "unknown", "desconocido", "n/a", "none") if x}
    s = lambda v: str(v).strip() if v is not None else ""  # noqa: E731
    out["title"] = s(data.get("title")).strip("\"'“”# ")
    out["summary"] = s(data.get("summary"))
    for t in data.get("topics") or []:
        if isinstance(t, dict):
            pts = [s(p) for p in (t.get("points") or []) if s(p)]
            if s(t.get("heading")) or pts:
                out["topics"].append({"heading": s(t.get("heading")) or "—", "points": pts})
    for key in ("decisions", "open_questions", "participants"):
        out[key] = [s(x) for x in (data.get(key) or []) if s(x)]
    for a in data.get("action_items") or []:
        if isinstance(a, dict) and s(a.get("task")):
            owner = s(a.get("owner"))
            owner = "" if owner.lower() in generic else owner
            out["action_items"].append({"task": s(a.get("task")), "owner": owner, "due": s(a.get("due"))})
        elif isinstance(a, str) and a.strip():
            out["action_items"].append({"task": a.strip(), "owner": "", "due": ""})
    skip = generic | ({me.lower()} if me else set())
    out["participants"] = list(dict.fromkeys(p for p in out["participants"] if p.lower() not in skip))
    return out


# Relleno de los modelos pequeños cuando un apartado no tiene nada: «Ninguno», «No se mencionó…»
_FILLER = re.compile(r"^\W*(?:(?:n/?a|none|nothing|ningun[oa]|nada)\W*|(?:not (?:mentioned|discussed|specified)|no information|"
                     r"sin información|no hay información|no se (?:mencion|especific|discuti)\w*)[^,;:]{0,60})$", re.I)


def has_content(notes: dict) -> bool:
    return bool(notes.get("summary") or notes.get("topics") or notes.get("markdown"))


def _with_sections(schema: dict, sections: list[str]) -> dict:
    """El esquema solo admite esos títulos: así hasta un modelo pequeño respeta los apartados."""
    schema = copy.deepcopy(schema)
    schema["properties"]["topics"]["items"]["properties"]["heading"]["enum"] = sections
    return schema


def _arrange(topics: list[dict], sections: list[str]) -> list[dict]:
    """Apartados en su orden y sin los que solo dicen «no se mencionó». Los modelos pequeños repiten los
    mismos puntos en todos los apartados: cada uno se queda solo en el primero."""
    seen: list[str] = []

    def is_new(point: str) -> bool:
        text = point.lower().strip(" .")
        if any(re.findall(r"\d+", text) == re.findall(r"\d+", s) and difflib.SequenceMatcher(None, text, s).ratio() > 0.9 for s in seen):
            return False
        seen.append(text)
        return True

    by_name: dict[str, list[str]] = {s: [] for s in sections}
    names = {s.lower(): s for s in sections}
    for t in topics:
        name = names.get(t["heading"].lower().strip(" :"), t["heading"])  # sin esquema puede inventar otro: se conserva
        by_name.setdefault(name, []).extend(t["points"])
    by_name = {n: [p for p in points if not _FILLER.match(p) and is_new(p)] for n, points in by_name.items()}
    return [{"heading": n, "points": p} for n, p in by_name.items() if p]


def _rules(template: dict) -> str:
    """Lo que el tipo de reunión añade al prompt."""
    rules = [template["focus"]] if template.get("focus") else []
    if sections := template.get("sections"):
        rules.append("Do not group by your own topics. Use only these headings for \"topics\", in this order, copied exactly: "
                     + ", ".join(f'"{s}"' for s in sections) + ". Put each fact under the one that fits best, once. "
                     "Leave out a heading when nothing was said about it.")
    rules += [BLOCK_EMPTY.format(b) for b in template.get("hide", [])]
    if template.get("length") in LENGTH_RULES:
        rules.append(LENGTH_RULES[template["length"]])
    return "".join(f"\n{i}. {r}" for i, r in enumerate(rules, 13))


def _outline(prompt: str) -> list[tuple[str, str]]:
    """Apartados que pide un prompt de formato libre: (título, cómo empieza cada línea)."""
    out: dict[str, str] = {}
    rows = [ln.strip() for ln in prompt.split("\n") if ln.strip()]
    for i, ln in enumerate(rows):
        if m := re.match(r"##+\s+(.+)", ln):
            following = rows[i + 1] if i + 1 < len(rows) else ""
            out[m[1].strip(" #:*")] = next((p for p in ("- [ ] ", "- ") if following.startswith(p.strip())), "")
    out.pop("title", None)
    return list(out.items())


def _outline_schema(outline: list[tuple[str, str]]) -> dict:
    lines = {"type": "array", "items": {"type": "string"}, "maxItems": 10}
    tasks = {**NOTES_SCHEMA["properties"]["action_items"], "maxItems": 10}
    return {"type": "object", "properties": {"title": {"type": "string"},
                                             **{name: tasks if prefix == "- [ ] " else lines for name, prefix in outline}},
            "required": ["title", *(name for name, _ in outline)]}


def _outline_markdown(data: dict, outline: list[tuple[str, str]], transcript: str, others: str) -> str:
    """Quita también lo que el modelo copió de la conversación en vez de resumirlo."""
    said = {ln.split(": ", 1)[-1].strip() for ln in transcript.split("\n")}

    def line(x) -> str:
        if not isinstance(x, dict):
            return str(x)
        owner, task, due = (str(x.get(k) or "").strip() for k in ("owner", "task", "due"))
        owner = "" if owner.lower() == others.lower() else owner  # «Otros» no es nadie en concreto
        return (f"{owner}: " if owner and task else "") + task + (f" ({due})" if due and due.lower() not in task.lower() else "")

    rows = [f"# {data.get('title', '')}"]
    for name, prefix in outline:
        found = [re.sub(r"^\s*(?:[-*•]\s+)?(?:\[[ xX]?\]\s*)?", "", line(x)).strip() for x in data.get(name) or []]
        found = [x for x in dict.fromkeys(found) if x and not _FILLER.match(x) and x.split(": ", 1)[-1] not in said]
        if found:
            rows += [f"## {name}", *(prefix + x for x in found), ""]
    return "\n".join(rows)


def make_notes(client: Ollama, transcript_lines: list[str], lang: str, user_name: str,
               date: str, duration_s: float, num_ctx: int,
               template: dict | None = None, user_notes: str = "", progress=None) -> tuple[dict, dict]:
    """Devuelve (notas, métricas). Reuniones largas: resume por partes y luego une.
    `template`: ver templates.py. En formato libre las notas traen "markdown" en vez de apartados."""
    template = template or {}
    free, long = bool(template.get("free") and template.get("focus")), template.get("length") == "long"
    extra = template.get("focus", "") if free else _rules(template)
    me, others = _labels(lang, user_name)
    language = LANG_NAMES.get(lang, "the same language as the transcript")
    budget_chars = int((num_ctx - RESERVED_TOKENS) * CHARS_PER_TOKEN)
    user_notes = user_notes[:MAX_USER_NOTES]
    if user_notes:
        budget_chars = max(1500, budget_chars - len(user_notes) - len(USER_NOTES_PROMPT))
    if extra:  # las instrucciones largas y las respuestas largas también ocupan contexto
        budget_chars = max(1500, budget_chars - max(0, len(extra) * (2 if free else 1) - 400) - (3000 if long or free else 0))
    text = "\n".join(transcript_lines)
    metrics = {"chunks": 1, "llm_seconds": 0.0}
    t0 = time.time()

    if len(text) <= budget_chars:
        source, user = "transcript", USER_PROMPT.format(date=date, duration=_fmt_duration(duration_s), transcript=text)
    else:
        chunks = split_chunks(transcript_lines, budget_chars)
        metrics["chunks"] = len(chunks)
        log.info("Transcripción larga: %d partes", len(chunks))
        sys_map = MAP_PROMPT.format(me=me, others=others, language=language)
        if template.get("focus"):
            sys_map += f"\n\nThe final notes will follow these instructions, so keep what they need:\n{template['focus'][:1500]}"
        partial = []
        for i, ch in enumerate(chunks, 1):
            if progress:
                progress(i, len(chunks) + 1)
            content, _ = client.chat(sys_map, f"Part {i} of {len(chunks)}:\n{ch}", None, num_ctx, 500)
            partial.append(f"[Part {i}]\n{content.strip()}")
        joined = "\n\n".join(partial)[:budget_chars]
        source = "notes"
        user = USER_PROMPT_REDUCE.format(date=date, duration=_fmt_duration(duration_s), transcript=joined)

    if user_notes:
        user += USER_NOTES_PROMPT.format(me=me, source=source, notes=user_notes)
    context = {"me": me, "others": others, "language": language, "source": source}
    if free:
        outline = _outline(template["focus"]) if getattr(client, "needs_schema", False) else []
        system = FREE_PROMPT.format(instructions=template["focus"], output=FREE_JSON if outline else FREE_MARKDOWN, **context)
        user += FREE_REMINDER.format(language=language, instructions=template["focus"])
    else:
        system = SYSTEM_PROMPT.format(**context) + extra
    if progress and metrics["chunks"] > 1:
        progress(metrics["chunks"] + 1, metrics["chunks"] + 1)
    sections = template.get("sections") or []
    if free:
        schema = _outline_schema(outline) if outline else None
    else:
        schema = _with_sections(NOTES_SCHEMA, sections) if sections else NOTES_SCHEMA
    content, stats = client.chat(system, user, schema, num_ctx, 2400 if long or free else 1500)
    metrics.update(stats)
    metrics["llm_seconds"] = round(time.time() - t0, 1)
    if free:
        if outline:
            try:
                content = _outline_markdown(json.loads(content), outline, text, others)
            except (json.JSONDecodeError, AttributeError):
                log.error("El modelo no devolvió JSON válido: %s", content[:300])
                return empty_notes(), metrics
        title, markdown = clean_markdown(content)
        return {**empty_notes(), "title": title, "markdown": markdown}, metrics
    try:
        notes = clean_notes(json.loads(content), me, others)
        if sections:
            notes["topics"] = _arrange(notes["topics"], sections)
        for block in template.get("hide", []):
            notes[block] = []
    except json.JSONDecodeError:
        log.error("El modelo no devolvió JSON válido: %s", content[:300])
        notes = empty_notes()
    return notes, metrics

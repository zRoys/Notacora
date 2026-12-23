"""Notas de reunión con un LLM local (Ollama): prompt, esquema, troceado y
gestión del servidor (se enciende al procesar y se apaga al terminar)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .config import IS_WIN, get_logger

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

    def has_model(self, model: str) -> bool:
        try:
            with self._open(self.url + "/api/tags", timeout=5) as r:
                names = {m["name"] for m in json.loads(r.read()).get("models", [])}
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
        if model.split(":")[0].startswith("qwen3"):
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


def make_notes(client: Ollama, transcript_lines: list[str], lang: str, user_name: str,
               date: str, duration_s: float, num_ctx: int,
               focus: str = "", user_notes: str = "", progress=None) -> tuple[dict, dict]:
    """Devuelve (notas, métricas). Reuniones largas: resume por partes y luego une."""
    me, others = _labels(lang, user_name)
    language = LANG_NAMES.get(lang, "the same language as the transcript")
    budget_chars = int((num_ctx - RESERVED_TOKENS) * CHARS_PER_TOKEN)
    user_notes = user_notes[:MAX_USER_NOTES]
    if user_notes:
        budget_chars = max(1500, budget_chars - len(user_notes) - len(USER_NOTES_PROMPT))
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
    system = SYSTEM_PROMPT.format(me=me, others=others, language=language, source=source)
    if focus:
        system += f"\n13. {focus}"
    if progress and metrics["chunks"] > 1:
        progress(metrics["chunks"] + 1, metrics["chunks"] + 1)
    content, stats = client.chat(system, user, NOTES_SCHEMA, num_ctx, 1500)
    metrics.update(stats)
    metrics["llm_seconds"] = round(time.time() - t0, 1)
    try:
        notes = clean_notes(json.loads(content), me, others)
    except json.JSONDecodeError:
        log.error("El modelo no devolvió JSON válido: %s", content[:300])
        notes = empty_notes()
    return notes, metrics

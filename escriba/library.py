"""Historial: lee las notas guardadas (.md/.txt) de la carpeta del usuario.

La carpeta es la única fuente de datos: no hay base de datos que sincronizar, así
que las notas se pueden editar, mover o borrar con cualquier programa.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from .config import get_logger
from .notes import HEADINGS, META_RE

log = get_logger("library")
_warned: set[Path] = set()  # la carpeta se relee a menudo: un aviso por archivo basta

_NAME = re.compile(r"^(\d{4}-\d\d-\d\d) (\d{4}) - (.+)$")
_LINE = re.compile(r"^(?:\*\*)?\[(\d+(?::\d\d){1,2})\] (.+?):(?:\*\*)? (.*)$")
_TASK = re.compile(r"^(- )?\[( |x|X)\] ")


@dataclass
class Note:
    path: Path
    title: str
    start: dt.datetime
    text: str

    @property
    def open_tasks(self) -> int:
        return sum(1 for ln in lines(body(self.text)) if (m := _TASK.match(ln)) and m[2] == " ")

    @property
    def duration(self) -> str:
        return prop(self.text, "duration")


def fold(text: str) -> str:
    """Minúsculas y sin acentos, para que "reunion" encuentre "Reunión"."""
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(c))


def _warn_once(path: Path, reason: object) -> None:
    if path not in _warned:
        _warned.add(path)
        log.warning("Problema al leer %s: %s", path.name, reason)


def read(path: Path) -> Note | None:
    m = _NAME.match(path.stem)
    if not m:
        return None  # no es una nota de Escriba
    try:
        start = dt.datetime.strptime(f"{m[1]} {m[2]}", "%Y-%m-%d %H%M")
    except ValueError:
        return None  # el nombre se parece, pero no lleva una fecha
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as e:  # guardada con otra codificación: mejor con algún símbolo raro que desaparecida
        _warn_once(path, e)
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as e:
        _warn_once(path, e)
        return None
    first = text.split("\n", 1)[0].lstrip("# ").strip()
    return Note(path, first or m[3], start, text)


def scan(folder: Path) -> list[Note]:
    """Todas las notas, la más reciente primero."""
    files = [p for p in folder.glob("*") if p.suffix in (".md", ".txt")] if folder.is_dir() else []
    return sorted((n for p in files if (n := read(p))), key=lambda n: (n.start, n.path.name), reverse=True)


def search(items: list[Note], query: str) -> list[Note]:
    """Notas que contienen todas las palabras, en el título, el resumen o la transcripción."""
    words = fold(query).split()
    return [n for n in items if all(w in fold(n.text) for w in words)] if words else items


def lines(text: str) -> list[str]:
    """Como str.split: `splitlines` corta también en separadores raros y descuadraría los números de línea."""
    return text.split("\n")


def _heading_index(rows: list[str], key: str) -> int | None:
    names = {h[key] for h in HEADINGS.values()}
    for i, ln in enumerate(rows):
        if ln.startswith("## ") and ln[3:].strip() in names:
            return i
        if ln.strip() in {n.upper() for n in names} and i + 1 < len(rows) and set(rows[i + 1].strip()) == {"-"}:
            return i
    return None


def body(text: str) -> str:
    """La nota sin la transcripción ni los metadatos."""
    text = META_RE.sub("", text)
    cut = text.find("\n---\n\n<details>")
    if cut >= 0:
        return text[:cut].rstrip() + "\n"
    rows = lines(text)
    i = _heading_index(rows, "transcript")
    return "\n".join(rows[:i]).rstrip() + "\n"


def prop(text: str, key: str) -> str:
    for h in HEADINGS.values():
        m = re.search(rf"^(?:- \*\*{h[key]}:\*\*|{h[key]}:) (.+)$", text, re.M)
        if m:
            return m[1].strip()
    return ""


def _seconds(ts: str) -> int:
    total = 0
    for part in ts.split(":"):
        total = total * 60 + int(part)
    return total


def segments(text: str) -> list[dict]:
    tail = text[len(body(text)) - 1:]
    return [{"start": _seconds(m[1]), "who": m[2], "text": m[3].strip()}
            for ln in lines(tail) if (m := _LINE.match(ln))]


def user_notes(text: str) -> str:
    if (m := META_RE.search(text)) and '"user_notes"' in m[1]:
        try:
            return json.loads(m[1])["user_notes"]
        except (ValueError, KeyError) as e:
            log.warning("Metadatos dañados; los apuntes se leen del texto: %s", e)
    lines_ = lines(body(text))
    i = _heading_index(lines_, "mine")
    if i is None:
        return ""
    md = lines_[i].startswith("## ")
    out = []
    for j, ln in enumerate(lines_[i + 1 if md else i + 2:], i + 1 if md else i + 2):
        following = lines_[j + 1].strip() if j + 1 < len(lines_) else ""
        if ln.startswith("## ") if md else (ln.isupper() and following and set(following) == {"-"}):
            break
        out.append(ln)
    return "\n".join(out).strip()


def metadata(note: Note) -> dict:
    """Datos para rehacer el resumen; las notas antiguas no traen el comentario y se deducen."""
    m = META_RE.search(note.text)
    if m:
        try:
            return json.loads(m[1])
        except ValueError as e:
            log.warning("Metadatos dañados en %s; se deducen del texto: %s", note.path.name, e)
    lang = "en" if re.search(r"^(- \*\*Duration:|Duration:)", note.text, re.M) else "es"
    dur = note.duration
    return {"start": note.start.isoformat(timespec="seconds"), "lang": lang, "app": prop(note.text, "app") or "?",
            "duration": _seconds(dur) if re.fullmatch(r"\d+(:\d\d){1,2}", dur) else 0}


def toggle_task(path: Path, index: int, expected: str) -> bool:
    """Marca o desmarca un pendiente. No toca nada si el archivo cambió mientras tanto."""
    raw = path.read_bytes().decode("utf-8")
    lines = raw.split("\n")
    if index >= len(lines) or lines[index].rstrip("\r") != expected or not (m := _TASK.match(expected)):
        return False
    a, b = m.span(2)
    lines[index] = lines[index][:a] + ("x" if m[2] == " " else " ") + lines[index][b:]
    path.write_bytes("\n".join(lines).encode("utf-8"))
    return True

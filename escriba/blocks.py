"""La nota como bloques (párrafo, viñeta, tarea, título…): lo que se ve y se edita, y su vuelta al archivo.

Al guardar solo cambian las líneas de los bloques tocados; el resto del archivo queda idéntico.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import NamedTuple

from . import library, notes


class Block(NamedTuple):
    kind: str  # p · li (viñeta) · task · h2 · h3 · say (intervención de la transcripción)
    text: str = ""  # con **negritas**; en `say`, «quién: qué dijo»
    done: bool = False
    ts: str = ""


Shown = tuple[int, int, Block]  # filas del archivo [desde, hasta) que ocupa un bloque
_TASK = re.compile(r"(?:- )?\[( |x|X)\] (.*)")
# Lo que se escribe al empezar un bloque, seguido de un espacio, para cambiar su tipo.
SHORTCUTS = {"-": ("li", False), "*": ("li", False), "+": ("li", False), "•": ("li", False), "[]": ("task", False),
             "[ ]": ("task", False), "[x]": ("task", True), "[X]": ("task", True), "#": ("h2", False), "##": ("h2", False),
             "###": ("h3", False)}


def section_of(heading: str) -> str:
    """Qué apartado es, por su título en cualquier idioma. "" si es uno propio."""
    name = heading.strip().lower()
    return next((k for h in notes.HEADINGS.values() for k in ("summary", "decisions", "actions", "questions", "mine")
                 if h[k].lower() == name), "")


def parse(line: str) -> Block:
    if line.startswith("## "):
        return Block("h2", line[3:])
    if m := _TASK.fullmatch(line):
        return Block("task", m[2], m[1] != " ")
    if line.startswith("### "):
        return Block("h3", line[4:])
    return Block("li", line[2:]) if line.startswith("- ") else Block("p", line)


def rows_of(b: Block, md: bool) -> list[str]:
    if b.kind == "h2" and not md:
        return [b.text.upper(), "-" * max(2, len(b.text))]
    mark = {"h2": "## ", "h3": "### ", "li": "- ", "task": f"{'- ' if md else ''}[{'x' if b.done else ' '}] "}
    return [mark.get(b.kind, "") + b.text]


def shown(rows: list[str], md: bool, tab: str) -> list[Shown]:
    """Los bloques de una pestaña. Se omiten el título y los datos, que ya están en la cabecera."""
    known = tuple(f"{'- **' if md else ''}{h[k]}:" for h in notes.HEADINGS.values() for k in ("date", "duration", "app", "people"))
    out: list[Shown] = []
    section = None  # None = todavía en la cabecera
    for i, ln in enumerate(rows):
        following = rows[i + 1] if i + 1 < len(rows) else ""
        if i == 0 or not ln.strip() or (not md and re.fullmatch(r"=+|-+", ln)) or (section is None and ln.startswith(known)):
            continue
        end, b = i + 1, parse(ln)
        if not md and following and set(following) == {"-"}:
            end, b = i + 2, Block("h2", ln.capitalize())
        if b.kind == "h2":
            section = section_of(b.text)
        if tab == "summary" or (tab == "actions" and b.kind == "task") or (
                tab == "decisions" and section == "decisions" and b.kind not in ("h2", "task")):
            out.append((i, end, b))
    return out


def _gap(before: str, after: str) -> bool:
    """¿Hace falta una línea en blanco entre dos filas para que otros programas no las junten?"""
    a, b = parse(before).kind, parse(after).kind
    return bool(before.strip() and after.strip()) and not (a == "h3" and b != "h2") and (a != b or a not in ("li", "task"))


def _insert(rows: list[str], at: int, new: list[str]) -> None:
    if at and _gap(rows[at - 1], new[0]):
        new = ["", *new]
    if at < len(rows) and _gap(new[-1], rows[at]):
        new = [*new, ""]
    rows[at:at] = new


def apply(rows: list[str], old: list[Shown], new: list[Block], md: bool, tab: str = "summary", lang: str = "es") -> list[str]:
    """Las filas del archivo con `new` en lugar de `old`. Los bloques vacíos no se guardan."""
    rows = list(rows)
    was = [tuple(rows_of(b, md)) for _, _, b in old]
    now = [tuple(rows_of(b, md)) for b in new if b.text.strip()]
    if not old:  # apartado vacío, o que aún no existe
        if not now:
            return rows
        heads = [end for _, end, b in shown(rows, md, "summary") if b.kind == "h2" and section_of(b.text) == tab]
        if heads:
            at = heads[0]
        else:
            while rows and not rows[-1].strip():
                rows.pop()
            at = len(rows)
            if tab != "summary":
                now.insert(0, tuple(rows_of(Block("h2", notes.HEADINGS[lang][tab]), md)))
        for block in reversed(now):
            _insert(rows, at, list(block))
        return rows
    head = 0
    while head < min(len(was), len(now)) and was[head] == now[head]:
        head += 1
    tail = 0
    while tail < min(len(was), len(now)) - head and was[-1 - tail] == now[-1 - tail]:
        tail += 1
    middle = SequenceMatcher(None, was[head:len(was) - tail], now[head:len(now) - tail], autojunk=False)
    for op, i1, i2, j1, j2 in reversed(middle.get_opcodes()):
        if op == "equal":
            continue
        i1, i2, j1, j2 = i1 + head, i2 + head, j1 + head, j2 + head
        both = min(i2 - i1, j2 - j1)  # corregidos: cada uno en su sitio
        at = old[i1 + both - 1][1] if i1 + both else old[0][0]
        for start, end, _ in reversed(old[i1 + both:i2]):
            del rows[start:end]
            if 0 < start < len(rows) and not rows[start - 1].strip() and not rows[start].strip():
                del rows[start]
        for block in reversed(now[j1 + both:j2]):
            _insert(rows, at, list(block))
        for k in reversed(range(both)):
            start, end, _ = old[i1 + k]
            after = rows[end:]
            fixed = list(now[j1 + k])
            same = parse(rows[start]).kind == parse(fixed[0]).kind
            rows[start:] = [*fixed, *after] if same else after
            if not same:
                _insert(rows, start, fixed)
    return rows


def with_title(rows: list[str], title: str) -> list[str]:
    """Cambia el título, que es siempre la primera línea."""
    old = rows[0].lstrip("# ").strip()
    if title == old or not title:
        return rows
    mark = re.match(r"#*\s*", rows[0])[0]
    out = [mark + title, *rows[1:]]
    if len(out) > 1 and out[1] and set(out[1]) == {"="}:
        out[1] = "=" * len(title)
    return out

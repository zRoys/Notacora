"""Escribir directamente sobre la nota ya con formato, sin ver marcas de Markdown.

`blocks` va a la par de las líneas del `Text`: la línea n muestra blocks[n - 1]. Todo cambio pasa por aquí para que
sigan a la par; por eso se interceptan las teclas que Tk usaría para editar por su cuenta.
"""
from __future__ import annotations

import re
import sys
import time
import tkinter as tk
from tkinter import ttk

from .blocks import SHORTCUTS, Block, parse, section_of
from .theme import C, FAMILY, SMALL, icon, px

_BOLD = re.compile(r"\*\*(.+?)\*\*")
_TASK_TEXT = re.compile(r"(?:\*\*(?P<owner>[^*]+)\*\*: )?(?P<task>.*?)(?: \((?:fecha|due): (?P<due>[^()]+)\))?")
_TYPED_BOLD = re.compile(r"\*\*([^*\s](?:[^*]*[^*\s])?)\*\*$")
_LINE_TAGS = {"li": "li", "task": "li", "h2": "h2", "h3": "h3"}
_ALT = 0x20000 if sys.platform == "win32" else 0x8
Pos = tuple[int, int]


class NoteEditor:
    def __init__(self, view: tk.Text, changed):
        self.view, self.changed = view, changed
        self.blocks: list[Block] = [Block("p")]
        self.boxes: dict[str, ttk.Checkbutton] = {}
        self.base, self.due = "p", "fecha"
        self.editable = False
        self._undo: list[tuple[list[Block], Pos]] = []
        self._redo: list[tuple[list[Block], Pos]] = []
        self._typing = 0.0  # hora de la última letra: lo seguido se deshace de una vez
        self._bold: bool | None = None  # Ctrl+B sin selección: vale para lo próximo que se escriba
        v = view
        for tag, options in (("h2", {"font": (FAMILY, 13, "bold"), "spacing1": px(18), "spacing3": px(6)}),
                             ("h3", {"font": (FAMILY, 11, "bold"), "spacing1": px(8)}), ("b", {"font": (FAMILY, 11, "bold")}),
                             ("meta", {"foreground": C.MUTED, "font": SMALL}), ("li", {"lmargin1": px(10), "lmargin2": px(26)}),
                             ("muted", {"foreground": C.MUTED}), ("done", {"foreground": C.MUTED, "overstrike": True}),
                             ("pre", {})):
            v.tag_configure(tag, **options)
        # Separadores de una sola posición: el cursor nunca cae dentro.
        self._dot, self._colon = tk.PhotoImage(master=v, width=px(18), height=px(11)), tk.PhotoImage(master=v, width=px(8), height=px(11))
        size = max(2, px(2))
        self._dot.put(C.MUTED, to=(px(8), px(5), px(8) + size, px(5) + size))
        for y in (px(3), px(9)):
            self._colon.put(C.FG, to=(px(1), y, px(1) + size, y + size))
        v.mark_set("w", "1.0")
        self.hint = tk.Label(v, bg=C.BG, fg=C.MUTED, font=(FAMILY, 11), cursor="xterm")
        self.hint.bind("<Button-1>", lambda e: v.focus_set())

        v.bindtags((*v.bindtags()[:2], "NoteEditor", *v.bindtags()[2:]))
        for event in ("<Key>", "<ButtonRelease-1>"):
            v.bind_class("NoteEditor", event, self._settle)
        bind = {"<Key>": self._key, "<Return>": self._enter, "<KP_Enter>": self._enter, "<BackSpace>": self._backspace,
                "<Delete>": self._delete_key, "<Left>": self._left, "<<Cut>>": self._cut, "<<Copy>>": self._copy,
                "<<Paste>>": self._paste, "<<Undo>>": lambda e: self._travel(self._undo, self._redo),
                "<<Redo>>": lambda e: self._travel(self._redo, self._undo), "<<PasteSelection>>": lambda e: "break",
                "<Control-Return>": self._toggle_here, "<Tab>": self._leave, "<Shift-Tab>": self._leave}
        for key in ("a", "A"):
            bind[f"<Control-{key}>"] = self._select_all
        for key in ("b", "B"):
            bind[f"<Control-{key}>"] = self._toggle_bold
        for key in ("y", "Y"):
            bind[f"<Control-{key}>"] = bind["<<Redo>>"]
        for key in ("d", "h", "i", "k", "o", "t"):  # Tk editaría con ellas por su cuenta
            bind[f"<Control-{key}>"] = lambda e: "break"
        for key in ("<Meta-d>", "<Meta-BackSpace>", "<Meta-Delete>"):
            bind[key] = lambda e: "break"
        for event, handler in bind.items():
            v.bind(event, handler)

    # --------------------------------------------------------- contenido
    def load(self, blocks: list[Block], base: str = "p", due: str = "fecha", hint: str = "", editable: bool = True):
        """`base`: tipo de los bloques nuevos. En las pestañas de tareas y decisiones todos son de ese tipo."""
        v = self.view
        v.configure(state="normal")
        self.base, self.due, self.editable = base, due, editable
        self._undo, self._redo, self._typing, self._bold = [], [], 0.0, None
        self.hint.configure(text=hint)
        v.delete("1.0", "end")
        self.boxes.clear()
        self.blocks = list(blocks) or [Block(base if editable else "p")]
        v.mark_set("w", "1.0")
        self._write(1, self.blocks)
        v.mark_set("insert", f"1.{self._lead(1)}")
        v.edit_modified(False)
        v.configure(state="normal" if editable else "disabled", cursor="xterm" if editable else "arrow",
                    highlightcolor=C.BG if editable else C.ACCENT)  # al escribir, el foco ya lo marca el cursor
        self._place_hint()

    def _place_hint(self):
        if len(self.blocks) == 1 and not self.blocks[0].text and self.hint["text"]:
            self.hint.place(x=px({"task": 42, "li": 28}.get(self.blocks[0].kind, 1)), y=px(1))
        else:
            self.hint.place_forget()

    def _write(self, n: int, blocks: list[Block]):
        """Dibuja los bloques en la marca «w», que está en la línea n, vacía."""
        v = self.view
        for i, b in enumerate(blocks):
            if i:
                v.insert("w", "\n", ("measure", *((_LINE_TAGS[blocks[i - 1].kind],) if blocks[i - 1].kind in _LINE_TAGS else ())))
            tags = ("measure", *((_LINE_TAGS[b.kind],) if b.kind in _LINE_TAGS else ()))
            if b.kind == "li":
                v.insert("w", "•  ", (*tags, "pre"))
            elif b.kind == "task":
                self._write_box(b, tags)
                self._write_task(b, (*tags, "done") if b.done else tags)
                continue
            elif b.kind == "h2" and (image := icon(section_of(b.text), C.ACCENT, 16) if section_of(b.text) else ""):
                at = v.index("w")
                v.image_create("w", image=image, padx=px(2))
                v.insert("w", "  ", (*tags, "pre"))
                for t in (*tags, "pre"):
                    v.tag_add(t, at)
            elif b.kind == "say":
                who, _, said = b.text.partition(": ")
                v.insert("w", f"{b.ts}  ", ("measure", "pre", "meta"), who, ("measure", "b"))
                v.image_create("w", image=self._colon)
                v.insert("w", said, ("measure",))
                continue
            if b.kind in ("h2", "h3"):
                v.insert("w", b.text, tags)
            else:
                self._write_inline(b.text, tags)

    def _write_inline(self, text: str, tags: tuple[str, ...]):
        pos, parts = 0, []
        for m in _BOLD.finditer(text):
            parts += [text[pos:m.start()], tags, m[1], (*tags, "b")]
            pos = m.end()
        self.view.insert("w", *parts, text[pos:], tags)

    def _write_box(self, b: Block, tags: tuple[str, ...]):
        # Casilla real: también se llega con Tab y se marca con Espacio.
        v, at = self.view, self.view.index("w")
        box = ttk.Checkbutton(v, variable=(var := tk.BooleanVar(v, value=b.done)), cursor="hand2")
        box.var = var
        box.configure(command=lambda: self._toggle(int(v.index(box).split(".")[0])))
        box.bind("<Destroy>", lambda e: self.boxes.pop(str(box), None))
        self.boxes[str(box)] = box
        v.window_create("w", window=box, padx=px(2))
        for t in (*tags, "pre"):
            v.tag_add(t, at)

    def _write_task(self, b: Block, tags: tuple[str, ...]):
        v, m = self.view, _TASK_TEXT.fullmatch(b.text)
        if m["owner"]:
            v.insert("w", m["owner"], (*tags, "b"))
            v.image_create("w", image=self._dot)
        self._write_inline(m["task"], tags)
        if m["due"]:
            v.image_create("w", image=self._dot)
            v.insert("w", m["due"], (*tags, "muted"))

    def _replace(self, first: int, last: int, blocks: list[Block], cursor: Pos | None = None):
        """Cambia las líneas first..last por `blocks` (nunca vacío)."""
        v = self.view
        v.delete(f"{first}.0", f"{last}.end")
        for tag in ("li", "h2", "h3", "done", "b", "muted", "meta", "pre"):  # el salto de línea que queda
            v.tag_remove(tag, f"{first}.0", f"{first + 1}.0")
        v.mark_set("w", f"{first}.0")
        self.blocks[first - 1:last] = blocks
        self._write(first, blocks)
        self._style(first + len(blocks) - 1)
        for n, b in enumerate(blocks, first):  # al unir trozos pueden quedar marcas repetidas: **a****b**
            self.blocks[n - 1] = b._replace(text=self._md(n, self._lead(n)))
        if cursor:
            self._go(*cursor)

    def _style(self, n: int):
        """Da el formato de la línea a lo recién escrito en ella."""
        v, b = self.view, self.blocks[n - 1]
        for tag in filter(None, ("measure", _LINE_TAGS.get(b.kind))):
            v.tag_add(tag, f"{n}.0", f"{n + 1}.0")
        if b.done:
            v.tag_add("done", f"{n}.{self._lead(n)}", f"{n}.end")

    # ----------------------------------------------------------- lectura
    def _lead(self, n: int) -> int:
        """Primera columna editable: antes van la viñeta, la casilla, el icono o el minuto."""
        span = self.view.tag_nextrange("pre", f"{n}.0", f"{n}.0 lineend")
        return int(span[1].split(".")[1]) if span and span[0] == f"{n}.0" else 0

    def _images(self, n: int, a: int, b: int | str) -> list[tuple[int, str]]:
        """Separadores entre dos columnas: (columna, imagen)."""
        return [(int(at.split(".")[1]), name.split("#")[0])
                for _, name, at in self.view.dump(f"{n}.{a}", f"{n}.{b}", image=True)]

    def _md(self, n: int, a: int, b: int | str = "end") -> str:
        """El texto entre dos columnas, con sus marcas."""
        v, kind = self.view, self.blocks[n - 1].kind
        start, end = f"{n}.{a}", f"{n}.{b}"
        if not v.compare(start, "<", end):
            return ""
        bold, before, runs = "b" in v.tag_names(start), "", []
        due = False
        for key, value, _ in v.dump(start, end, text=True, tag=True, image=True):
            if key in ("tagon", "tagoff"):
                if value == "b":
                    bold = key == "tagon"
            elif key == "text":
                runs.append((value.replace("\n", ""), bold))
            elif value.split("#")[0] == str(self._colon):
                before, runs = ("".join(t for t, _ in runs).replace(": ", " ").strip() or "?") + ": ", []
            elif kind == "task" and not before and runs and all(on or not t.strip() for t, on in runs) and not due:
                before, runs = f"**{''.join(t for t, _ in runs).strip()}**: ", []
            else:
                before, runs, due = before + self._marked(runs, kind).rstrip(), [], True
        if due:
            date = re.sub(r"[()]", "", "".join(t for t, _ in runs)).strip()
            return before + (f" ({self.due}: {date})" if date else "")
        return before + self._marked(runs, kind)

    @staticmethod
    def _marked(runs: list[tuple[str, bool]], kind: str) -> str:
        joined: list[tuple[str, bool]] = []
        for text, bold in runs:
            if joined and joined[-1][1] == bold:
                text = joined.pop()[0] + text
            joined.append((text, bold))
        out = ""
        for text, bold in joined:
            core = text.strip()
            if bold and core and kind not in ("h2", "h3", "say"):  # los espacios, fuera de las marcas
                i = text.index(core)
                text = f"{text[:i]}**{core}**{text[i + len(core):]}"
            out += text
        return out

    def _touched(self, n: int):
        b = self.blocks[n - 1]
        self.blocks[n - 1] = b._replace(text=self._md(n, self._lead(n)))
        self._style(n)
        self._done()

    def _done(self):
        self.view.edit_modified(False)
        self._place_hint()
        self.view.see("insert")
        self.changed()

    # ------------------------------------------------------------ cursor
    def _cursor(self, mark: str = "insert") -> Pos:
        n, c = self.view.index(mark).split(".")
        return int(n), int(c)

    def _go(self, n: int, c: int):
        self.view.mark_set("insert", f"{n}.{max(c, self._lead(n))}")
        self.view.tag_remove("sel", "1.0", "end")
        self.view.see("insert")

    def _end(self, n: int) -> int:
        return self._cursor(f"{n}.end")[1]

    def _settle(self, e=None):
        """Después de que Tk mueva el cursor (o de una tecla no prevista)."""
        if not self.editable:
            return
        n, c = self._cursor()
        if c < self._lead(n):
            self.view.mark_set("insert", f"{n}.{self._lead(n)}")
        if self.view.edit_modified():
            self._touched(n)
        self._bold = None

    def _selection(self) -> tuple[Pos, Pos] | None:
        if not self.view.tag_ranges("sel"):
            return None
        a, b = self._cursor("sel.first"), self._cursor("sel.last")
        b = min(b, (len(self.blocks), self._end(len(self.blocks))))
        if b[0] > a[0] and b[1] == 0:  # el salto final de una línea entera no cuenta
            b = (b[0] - 1, self._end(b[0] - 1))
        return tuple((n, max(c, self._lead(n))) for n, c in (a, b))

    def _left(self, e):
        n, c = self._cursor()
        if n > 1 and c <= self._lead(n) and not e.state & 0x5 and not self.view.tag_ranges("sel"):
            self._go(n - 1, self._end(n - 1))
            return "break"
        return None

    def _leave(self, e):  # Tab sale del texto, como en el resto de la ventana
        (self.view.tk_focusPrev() if e.keysym != "Tab" or e.state & 1 else self.view.tk_focusNext()).focus_set()
        return "break"

    def _select_all(self, e=None):
        self.view.tag_add("sel", "1.0", "end-1c")
        return "break"

    # ---------------------------------------------------------- deshacer
    def _begin(self, typing: bool = False):
        now = time.monotonic()
        if not (typing and now - self._typing < 1):
            self._undo.append((list(self.blocks), self._cursor()))
            del self._undo[:-200]
        self._typing = now if typing else 0.0
        self._redo.clear()

    def _travel(self, source: list, target: list):
        if self.editable and source:
            target.append((list(self.blocks), self._cursor()))
            new, cursor = source.pop()
            old, a = self.blocks, 0
            while a < min(len(old), len(new)) - 1 and old[a] == new[a]:
                a += 1
            z = 0
            while z < min(len(old), len(new)) - a - 1 and old[-1 - z] == new[-1 - z]:
                z += 1
            self._replace(a + 1, len(old) - z, new[a:len(new) - z], cursor)
            self._typing = 0.0
            self._done()
        return "break"

    # ---------------------------------------------------------- escribir
    def _key(self, e):
        if not self.editable or not e.char or not e.char.isprintable() or bool(e.state & 0x4) != bool(e.state & _ALT):
            return None  # atajo o tecla de movimiento. Ctrl y Alt juntos son AltGr: @, #, [
        self.type(e.char)
        return "break"

    def type(self, text: str):
        """Escribe en el cursor, sobre la selección si la hay."""
        self._begin(typing=not self.view.tag_ranges("sel"))
        self._erase_selection()
        v = self.view
        n, c = self._cursor()
        v.insert("insert", text)
        if self._bold is not None:
            (v.tag_add if self._bold else v.tag_remove)("b", f"{n}.{c}", "insert")
        self._touched(n)
        if text == " ":
            self._shortcut(n)
        elif text == "*":
            self._typed_bold(n)

    def _shortcut(self, n: int):
        b, lead, c = self.blocks[n - 1], self._lead(n), self._cursor()[1]
        kind, done = SHORTCUTS.get(self.view.get(f"{n}.{lead}", f"{n}.{c - 1}"), ("", False))
        if kind and self.base == "p" and b.kind not in ("say", kind):
            self._begin()  # al deshacer reaparece lo que se tecleó
            self._replace(n, n, [Block(kind, self._md(n, c), done)], (n, 0))
            self._done()

    def _typed_bold(self, n: int):
        v, c = self.view, self._cursor()[1]
        m = _TYPED_BOLD.search(v.get(f"{n}.{self._lead(n)}", "insert"))
        if m and self.blocks[n - 1].kind in ("p", "li", "task"):
            a = c - len(m[0])
            if not self._images(n, a, c):
                self._begin()
                v.delete(f"{n}.{c - 2}", f"{n}.{c}")
                v.delete(f"{n}.{a}", f"{n}.{a + 2}")
                v.tag_add("b", f"{n}.{a}", f"{n}.{c - 4}")
                self._touched(n)

    def _toggle_bold(self, e=None):
        if not self.editable:
            return "break"
        if not (span := self._selection()):
            now = "b" in self.view.tag_names("insert-1c") if self._bold is None else self._bold
            self._bold = not now
            return "break"
        self._begin()
        (n1, c1), (n2, c2) = span
        change = self.view.tag_remove if "b" in self.view.tag_names(f"{n1}.{c1}") else self.view.tag_add
        for n in range(n1, n2 + 1):
            if self.blocks[n - 1].kind in ("p", "li", "task"):
                change("b", f"{n}.{c1 if n == n1 else self._lead(n)}", f"{n}.{c2 if n == n2 else 'end'}")
                self._touched(n)
        return "break"

    def _toggle_here(self, e=None):
        n = self._cursor()[0]
        if self.editable and self.blocks[n - 1].kind == "task":
            self._toggle(n)
        return "break"

    def _toggle(self, n: int):
        self._begin()
        b = self.blocks[n - 1] = self.blocks[n - 1]._replace(done=not self.blocks[n - 1].done)
        self.boxes[self.view.window_cget(f"{n}.0", "window")].var.set(b.done)
        self.view.tag_remove("done", f"{n}.0", f"{n}.end")
        self._style(n)
        self._done()

    # -------------------------------------------- partir, unir y borrar
    def _said(self, n: int) -> int:
        """Columna donde empieza lo dicho, después del nombre."""
        return next((c + 1 for c, name in self._images(n, self._lead(n), "end") if name == str(self._colon)), self._lead(n))

    def _enter(self, e=None):
        if not self.editable:
            return "break"
        self._begin()
        self._erase_selection()
        n, c = self._cursor()
        b, lead = self.blocks[n - 1], self._lead(n)
        if b.kind == "say":
            if c < self._said(n):
                return "break"
            who = b.text.partition(": ")[0]
            pair = [b._replace(text=self._md(n, lead, c).rstrip()), b._replace(text=f"{who}: {self._md(n, c).lstrip()}")]
            if not self._md(n, self._said(n), c).strip():
                pair[0] = b._replace(text=f"{who}: ")
        elif not b.text.strip() and b.kind != "p":  # en un elemento vacío, Intro sale de la lista
            if self.base == "p":
                self._replace(n, n, [Block("p")], (n, 0))
                self._done()
            return "break"
        else:
            left = self._md(n, lead, c)
            again = b.kind if b.kind in ("li", "task") else "p"
            pair = [b._replace(text=left), Block(again, self._md(n, c))]
            if b.kind in ("h2", "h3") and not left:
                pair = [Block("p"), b]
        self._replace(n, n, pair)
        self._go(n + 1, self._said(n + 1) if b.kind == "say" else 0)
        self._done()
        return "break"

    def _join(self, n: int):
        """Une la línea n + 1 al final de la n."""
        a, b = self.blocks[n - 1:n + 1]
        at = self._end(n)
        if a.kind == "say":
            said = b.text.partition(": ")[2]
            new = a._replace(text=f"{a.text.rstrip()} {said}".rstrip() if said else a.text)
        elif not a.text:
            new, at = b, 0
        else:
            new = a._replace(text=a.text + b.text)
        self._replace(n, n + 1, [new], (n, at))
        self._done()

    def _backspace(self, e):
        if not self.editable or self._cut_selection():
            return "break"
        n, c = self._cursor()
        b = self.blocks[n - 1]
        if c > self._lead(n):
            self._erase_near(n, self._word(n, c, -1) if e.state & 0x4 else c - 1, c)
        elif b.kind not in ("p", "say") and self.base == "p":  # primero quita el formato; después une
            self._begin()
            self._replace(n, n, [Block("p", b.text)], (n, 0))
            self._done()
        elif n > 1:
            self._begin()
            self._join(n - 1)
        return "break"

    def _delete_key(self, e):
        if not self.editable or self._cut_selection():
            return "break"
        n, c = self._cursor()
        if c < self._end(n):
            self._erase_near(n, c, self._word(n, c, 1) if e.state & 0x4 else c + 1)
        elif n < len(self.blocks):
            self._begin()
            self._join(n)
        return "break"

    def _word(self, n: int, c: int, step: int) -> int:
        """Hasta dónde borra Ctrl+Retroceso o Ctrl+Supr, sin pasar de un separador."""
        stops = [at for at, _ in self._images(n, self._lead(n), "end")]
        if step < 0:
            a = max([self._lead(n), *(s + 1 for s in stops if s < c)])
            m = re.search(r"\w*\W*$", self.view.get(f"{n}.{a}", f"{n}.{c}"))
            return min(c - 1, c - len(m[0]))
        z = min([self._end(n), *(s for s in stops if s >= c)])
        m = re.match(r"\W*\w*", self.view.get(f"{n}.{c}", f"{n}.{z}"))
        return max(c + 1, c + len(m[0]))

    def _erase_near(self, n: int, a: int, b: int):
        v = self.view
        if self._images(n, a, b):
            if self.blocks[n - 1].kind == "say":  # los dos puntos separan el nombre: se saltan
                return self._go(n, a if self._cursor()[1] == b else b)
            self._begin()
            v.delete(f"{n}.{a}", f"{n}.{b}")
            v.insert(f"{n}.{a}", " ")
            v.mark_set("insert", f"{n}.{a}")
        else:
            self._begin(typing=True)
            v.delete(f"{n}.{a}", f"{n}.{b}")
        self._touched(n)

    def _cut_selection(self) -> bool:
        if not self.view.tag_ranges("sel"):
            return False
        self._begin()
        self._erase_selection()
        self._done()
        return True

    def _erase_selection(self):
        if not (span := self._selection()):
            return
        (n1, c1), (n2, c2) = span
        if n1 == n2 and not self._images(n1, c1, c2):
            self.view.delete(f"{n1}.{c1}", f"{n1}.{c2}")
            self.view.mark_set("insert", f"{n1}.{c1}")
            self.blocks[n1 - 1] = self.blocks[n1 - 1]._replace(text=self._md(n1, self._lead(n1)))
            return
        b, lead = self.blocks[n1 - 1], self._lead(n1)
        left = self._md(n1, lead, c1)
        if b.kind == "say":
            if c1 < self._said(n1):
                left = f"{left.strip() or '?'}: "
            text = left + self._md(n2, max(c2, self._said(n2)))
        else:
            text = left + self._md(n2, c2)
        self._replace(n1, n2, [b._replace(text=text)], (n1, c1))

    # ------------------------------------------------------ portapapeles
    def _copy(self, e=None):
        if span := self._selection():
            (n1, c1), (n2, c2) = span
            if n1 == n2:
                text = self._md(n1, c1, c2).replace("**", "")
            else:
                mark = {"li": "- ", "h2": "## ", "h3": "### "}
                out = []
                for n in range(n1, n2 + 1):
                    b = self.blocks[n - 1]
                    part = self._md(n, c1 if n == n1 else self._lead(n), c2 if n == n2 else "end")
                    lead = f"[{b.ts}] " if b.kind == "say" else f"- [{'x' if b.done else ' '}] " if b.kind == "task" else mark.get(b.kind, "")
                    out.append(lead + part if n > n1 or c1 == self._lead(n1) else part)
                text = "\n".join(out)
            self.view.clipboard_clear()
            self.view.clipboard_append(text)
        return "break"

    def _cut(self, e=None):
        self._copy()
        if self.editable:
            self._cut_selection()
        return "break"

    def _paste(self, e=None):
        try:
            text = self.view.clipboard_get()
        except tk.TclError:  # vacío, o una imagen
            return "break"
        if self.editable:
            self.paste(text)
        return "break"

    def paste(self, text: str):
        lines = [re.sub(r"[\t\x00-\x08\x0b-\x1f]", " ", ln).rstrip() for ln in re.split(r"\r\n|\r|\n", text)]
        lines = [ln for ln in lines if ln.strip()]
        if not lines:
            if text and text.isspace() and "\n" not in text:
                self.type(" ")
            return
        self._begin()
        self._erase_selection()
        n, c = self._cursor()
        b, lead = self.blocks[n - 1], self._lead(n)
        if b.kind == "say":
            lines = [" ".join(ln.strip() for ln in lines)]
        left, right = self._md(n, lead, c), self._md(n, c)
        if len(lines) == 1 and (left or right or b.kind != "p"):
            self.view.insert("insert", lines[0].replace("**", ""))
            return self._touched(n)
        new = [parse(ln.lstrip()) for ln in lines]
        if self.base != "p":  # aquí todo es una tarea, o una decisión
            new = [Block(self.base, x.text, x.done and self.base == "task") for x in new]
        if left or b.kind != "p":
            new[0] = b._replace(text=left + new[0].text)
        size = len(re.sub(r"\*\*", "", right))
        new[-1] = new[-1]._replace(text=new[-1].text + right)
        self._replace(n, n, new)
        last = n + len(new) - 1
        self._go(last, self._end(last) - size)
        self._done()

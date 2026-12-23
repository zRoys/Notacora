"""Historial de reuniones agrupado por fecha. Solo dibuja las filas a la vista: con cientos de notas cuesta lo mismo."""
from __future__ import annotations

import tkinter as tk
from bisect import bisect_right
from dataclasses import dataclass
from tkinter import font

from .theme import C, BOLD, SMALL, px


def fit(text: str, width: int, measure) -> str:
    """Recorta con "…" solo si no cabe. `measure(texto)` da el ancho."""
    if measure(text) <= width:
        return text
    while text and measure(text.rstrip() + "…") > width:
        text = text[:-1]
    return text.rstrip() + "…"


@dataclass
class Row:
    key: str | None  # None = cabecera de grupo
    title: str
    detail: str
    y: int
    height: int


class NoteList(tk.Canvas):
    def __init__(self, parent, on_select, on_open, on_scroll):
        super().__init__(parent, bg=C.PANEL, highlightthickness=0, takefocus=1, width=1, height=1, yscrollincrement=px(18),
                         yscrollcommand=self._scrolled)
        self.on_select, self.on_scroll = on_select, on_scroll
        self.rows: list[Row] = []
        self.tops: list[int] = []
        self.index: dict[str, int] = {}
        self.selected: str | None = None
        self.hover: str | None = None
        self._job = None
        self._bold, self._small = font.Font(root=self, font=BOLD), font.Font(root=self, font=SMALL)
        self.bind("<Configure>", lambda e: self._region())
        self.bind("<Button-1>", self._click)
        self.bind("<Double-1>", lambda e: self._at(e.y) and on_open())
        self.bind("<Motion>", lambda e: self._hover(self._at(e.y)))
        self.bind("<Leave>", lambda e: self._hover(None))
        for event in ("<FocusIn>", "<FocusOut>"):
            self.bind(event, lambda e: self._later())
        self.bind("<MouseWheel>", lambda e: self._wheel(-3 if e.delta > 0 else 3))
        self.bind("<Button-4>", lambda e: self._wheel(-3))
        self.bind("<Button-5>", lambda e: self._wheel(3))
        for key, step in (("Up", -1), ("Down", 1), ("Prior", -8), ("Next", 8), ("Home", -10**9), ("End", 10**9)):
            self.bind(f"<{key}>", lambda e, s=step: self._move(s))
        self.bind("<Return>", lambda e: on_open())

    def fill(self, groups: list[tuple[str, list[tuple[str, str, str]]]]):
        """`groups`: (fecha, [(clave, título, detalle)])."""
        self.rows, y = [], 0
        for label, notes in groups:
            self.rows.append(Row(None, label, "", y, px(38)))
            y += px(38)
            for key, title, detail in notes:
                self.rows.append(Row(key, title, detail, y, px(50)))
                y += px(50)
        self.tops = [r.y for r in self.rows]
        self.index = {r.key: i for i, r in enumerate(self.rows) if r.key}
        if self.selected not in self.index:
            self.selected = None
        self.hover = None
        self._region()

    def select(self, key: str, see: bool = True):
        self.selected = key
        if see:
            self.see(key)
        self._later()

    def see(self, key: str):
        i = self.index[key]
        r = self.rows[i]
        first = self.rows[i - 1].y if i and self.rows[i - 1].key is None else r.y  # con su fecha
        top, height, total = self.canvasy(0), self.winfo_height(), max(1, self._total())
        if first < top:
            self.yview_moveto(first / total)
        elif height > 1 and r.y + r.height > top + height:
            self.yview_moveto((r.y + r.height - height + px(18)) / total)

    # ----------------------------------------------------------- interno
    def _total(self) -> int:
        return self.rows[-1].y + self.rows[-1].height + px(8) if self.rows else 0

    def _region(self):
        self.configure(scrollregion=(0, 0, self.winfo_width(), max(self._total(), self.winfo_height())))
        self._later()

    def _scrolled(self, first, last):
        self.on_scroll(first, last)
        self._later()

    def _later(self):
        if self._job is None:
            self._job = self.after_idle(self._draw)

    def _wheel(self, units: int):
        if self._total() > self.winfo_height():
            self.yview_scroll(units, "units")

    def _at(self, y: int) -> str | None:
        y = self.canvasy(y)
        i = bisect_right(self.tops, y) - 1
        return self.rows[i].key if i >= 0 and y < self.rows[i].y + self.rows[i].height else None

    def _hover(self, key: str | None):
        if key != self.hover:
            self.hover = key
            self.configure(cursor="hand2" if key else "")
            self._later()

    def _click(self, e):
        self.focus_set()
        if (key := self._at(e.y)) and key != self.selected:
            self.select(key)
            self.on_select()

    def _move(self, step: int) -> str:
        keys = list(self.index)
        if keys:
            now = keys.index(self.selected) if self.selected else -1
            key = keys[max(0, min(len(keys) - 1, now + step))]
            if key != self.selected:
                self.select(key)
                self.on_select()
        return "break"

    def _draw(self):
        self._job = None
        self.delete("all")
        width, top = self.winfo_width(), self.canvasy(0)
        bottom = top + self.winfo_height()
        focused = self.focus_get() is self
        for r in self.rows[max(0, bisect_right(self.tops, top) - 1):]:
            if r.y > bottom:
                break
            if r.key is None:
                y = r.y + r.height - px(13)
                item = self.create_text(px(14), y, text=r.title, anchor="w", fill=C.MUTED, font=SMALL)
                self.create_line(self.bbox(item)[2] + px(8), y, width - px(12), y, fill=C.LINE)
                continue
            chosen = r.key == self.selected
            if chosen or r.key == self.hover:
                self.create_rectangle(px(8), r.y, width - px(8), r.y + r.height - px(2), fill=C.SELECTED if chosen else C.SOFT,
                                      outline=C.ACCENT if chosen and focused else "")
            if chosen:
                self.create_rectangle(px(8), r.y, px(11), r.y + r.height - px(2), fill=C.ACCENT, outline="")
            room = width - px(36)
            self.create_text(px(20), r.y + px(16), anchor="w", fill=C.FG, font=BOLD, text=fit(r.title, room, self._bold.measure))
            self.create_text(px(20), r.y + px(34), anchor="w", fill=C.FG if chosen else C.MUTED, font=SMALL,
                             text=fit(r.detail, room, self._small.measure))

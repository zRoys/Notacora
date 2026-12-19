"""Píldora flotante: indica que se está grabando y permite pausar/detener."""
from __future__ import annotations

import tkinter as tk

from .config import IS_WIN

BG, FG, MUTED = "#1e1f22", "#f2f2f2", "#9aa0a6"
RED, RED_DIM, AMBER, GREEN, GRAY = "#ff4d4f", "#8f2b2c", "#f5a623", "#34c759", "#7a7a7a"
KEY = "#010203"  # color que se vuelve transparente (solo Windows)
W, H = 236, 44
FONT = ("Segoe UI", 10) if IS_WIN else ("DejaVu Sans", 10)
SYMBOLS = ("Segoe UI Symbol", 11) if IS_WIN else ("DejaVu Sans", 11)


class Pill:
    def __init__(self, root: tk.Tk, on_pause, on_stop):
        self.on_pause, self.on_stop = on_pause, on_stop
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        rounded = False
        try:
            self.win.attributes("-transparentcolor", KEY)
            rounded = True
        except tk.TclError:  # Linux/macOS: ventana rectangular
            pass
        outer = KEY if rounded else BG
        self.win.configure(bg=outer)
        sw = self.win.winfo_screenwidth()
        self.win.geometry(f"{W}x{H}+{sw - W - 24}+24")
        c = self.c = tk.Canvas(self.win, width=W, height=H, bg=outer, highlightthickness=0)
        c.pack()
        if rounded:
            c.create_oval(0, 0, H, H, fill=BG, outline=BG)
            c.create_oval(W - H, 0, W, H, fill=BG, outline=BG)
            c.create_rectangle(H // 2, 0, W - H // 2, H, fill=BG, outline=BG)
        self.dot = c.create_oval(14, 15, 28, 29, fill=RED, outline="")
        self.text = c.create_text(38, H // 2, anchor="w", fill=FG, font=FONT, text="")
        self.btn_pause = c.create_text(W - 56, H // 2, fill=FG, font=SYMBOLS, text="⏸")
        self.btn_stop = c.create_text(W - 26, H // 2, fill=FG, font=SYMBOLS, text="⏹")
        c.tag_bind(self.btn_pause, "<Button-1>", lambda e: self.on_pause())
        c.tag_bind(self.btn_stop, "<Button-1>", lambda e: self.on_stop())
        for b in (self.btn_pause, self.btn_stop):
            c.tag_bind(b, "<Enter>", lambda e, b=b: c.itemconfigure(b, fill=RED))
            c.tag_bind(b, "<Leave>", lambda e, b=b: c.itemconfigure(b, fill=FG))
        c.bind("<ButtonPress-1>", self._press)
        c.bind("<B1-Motion>", self._drag)
        self._click = None
        self._pulse_on = True
        self.state = "hidden"
        self.win.withdraw()

    def _press(self, e):
        self._dx, self._dy = e.x, e.y
        if self._click:  # solo en "listo": abre la nota (los botones están ocultos)
            self._click()

    def _drag(self, e):
        self.win.geometry(f"+{self.win.winfo_x() + e.x - self._dx}+{self.win.winfo_y() + e.y - self._dy}")

    def show(self, state: str, text: str = "", click=None):
        self.state, self._click = state, click
        color = {"recording": RED, "paused": GRAY, "processing": AMBER, "done": GREEN, "error": RED}[state]
        self.c.itemconfigure(self.dot, fill=color)
        self.c.itemconfigure(self.text, text=text, fill=MUTED if state == "paused" else FG)
        buttons = "normal" if state in ("recording", "paused") else "hidden"
        self.c.itemconfigure(self.btn_pause, state=buttons, text="▶" if state == "paused" else "⏸")
        self.c.itemconfigure(self.btn_stop, state=buttons)
        self.win.deiconify()
        self.win.lift()

    def set_text(self, text: str):
        self.c.itemconfigure(self.text, text=text)

    def pulse(self):
        if self.state == "recording":
            self._pulse_on = not self._pulse_on
            self.c.itemconfigure(self.dot, fill=RED if self._pulse_on else RED_DIM)

    def hide(self):
        self.state = "hidden"
        self.win.withdraw()

"""Píldora flotante: botón de grabar (modo manual), estado de la grabación y menú.

Estados: idle (botón "Grabar", solo en modo manual), recording, paused, processing,
done (clic para abrir la nota) y error. Clic derecho: menú con la detección automática.
"""
from __future__ import annotations

import tkinter as tk

from .config import IS_WIN

BG, FG, MUTED = "#1e1f22", "#f2f2f2", "#9aa0a6"
RED, RED_DIM, AMBER, GREEN, GRAY = "#ff4d4f", "#8f2b2c", "#f5a623", "#34c759", "#7a7a7a"
KEY = "#010203"  # color que se vuelve transparente (solo Windows)
W, W_IDLE, H = 236, 112, 44
FONT = ("Segoe UI", 10) if IS_WIN else ("DejaVu Sans", 10)
SYMBOLS = ("Segoe UI Symbol", 11) if IS_WIN else ("DejaVu Sans", 11)
CLICK_SLOP = 4  # px: si el puntero se mueve más, es un arrastre y no un clic



def recording_label(failed: set[str], paused: bool) -> str:
    """Texto durante la grabación; avisa si falló una pista ("me" = micrófono, "others" = sistema)."""
    if "me" in failed:
        return "⚠ Sin tu voz"
    if "others" in failed:
        return "⚠ Solo tu voz"
    return "En pausa" if paused else "Grabando"


class Pill:
    def __init__(self, root: tk.Tk, on_pause, on_stop, on_record=None, menu: dict | None = None):
        """`menu`: {"auto_var": BooleanVar, "on_auto": fn, "on_folder": fn, "on_quit": fn, "can_quit": fn}."""
        self.on_pause, self.on_stop, self.on_record = on_pause, on_stop, on_record
        self.root, self.menu_cfg = root, menu or {}
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.rounded = False
        try:
            self.win.attributes("-transparentcolor", KEY)
            self.rounded = True
        except tk.TclError:  # Linux/macOS: ventana rectangular
            pass
        self.outer = KEY if self.rounded else BG
        self.win.configure(bg=self.outer)
        self.w = W
        sw = self.win.winfo_screenwidth()
        self.win.geometry(f"{W}x{H}+{sw - W - 24}+24")
        c = self.c = tk.Canvas(self.win, width=W, height=H, bg=self.outer, highlightthickness=0)
        c.pack()
        self._draw_bg(W)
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
        c.bind("<ButtonRelease-1>", self._release)
        c.bind("<Button-3>", self._popup)          # clic derecho (Windows/Linux)
        c.bind("<Control-Button-1>", self._popup)  # alternativa sin botón derecho
        self._click = None
        self._moved = False
        self._pulse_on = True
        self.state = "hidden"
        self.win.withdraw()

    # ------------------------------------------------------------ dibujo
    def _draw_bg(self, w: int):
        c = self.c
        c.delete("bg")
        if self.rounded:
            c.create_oval(0, 0, H, H, fill=BG, outline=BG, tags="bg")
            c.create_oval(w - H, 0, w, H, fill=BG, outline=BG, tags="bg")
            c.create_rectangle(H // 2, 0, w - H // 2, H, fill=BG, outline=BG, tags="bg")
        c.tag_lower("bg")

    def _resize(self, w: int):
        if w == self.w:
            return
        right = self.win.winfo_x() + self.w  # conserva el borde derecho donde el usuario la dejó
        self.w = w
        self.c.configure(width=w)
        self._draw_bg(w)
        self.c.coords(self.btn_pause, w - 56, H // 2)
        self.c.coords(self.btn_stop, w - 26, H // 2)
        self.win.geometry(f"{w}x{H}+{right - w}+{self.win.winfo_y()}")

    # ----------------------------------------------------------- ratón
    def _press(self, e):
        self._dx, self._dy, self._moved = e.x, e.y, False

    def _drag(self, e):
        if abs(e.x - self._dx) > CLICK_SLOP or abs(e.y - self._dy) > CLICK_SLOP:
            self._moved = True
        if self._moved:
            self.win.geometry(f"+{self.win.winfo_x() + e.x - self._dx}+{self.win.winfo_y() + e.y - self._dy}")

    def _release(self, e):
        if not self._moved and self._click and not (e.state & 0x0004):  # sin Ctrl (eso abre el menú)
            self._click()

    def _popup(self, e):
        m = self.menu_cfg
        if not m:
            return
        menu = tk.Menu(self.win, tearoff=0)
        if "auto_var" in m:
            menu.add_checkbutton(label="Detectar reuniones automáticamente", variable=m["auto_var"],
                                 command=m["on_auto"])
        if "on_folder" in m:
            menu.add_command(label="Abrir carpeta de notas", command=m["on_folder"])
        if "on_quit" in m:
            menu.add_separator()
            can_quit = m.get("can_quit", lambda: True)()
            menu.add_command(label="Salir de Escriba" if can_quit else "Salir (espera a que termine)",
                             command=m["on_quit"], state="normal" if can_quit else "disabled")
        try:
            menu.tk_popup(e.x_root, e.y_root)
        finally:
            menu.grab_release()

    # ----------------------------------------------------------- estados
    def show(self, state: str, text: str = "", click=None):
        self.state, self._click = state, click
        if state == "idle":
            self._click = self.on_record
            text = text or "Grabar"
        self._resize(W_IDLE if state == "idle" else W)
        color = {"idle": RED, "recording": RED, "paused": GRAY, "processing": AMBER,
                 "done": GREEN, "error": RED}[state]
        self.c.itemconfigure(self.dot, fill=color)
        self.c.itemconfigure(self.text, text=text, fill=MUTED if state == "paused" else FG)
        buttons = "normal" if state in ("recording", "paused") else "hidden"
        self.c.itemconfigure(self.btn_pause, state=buttons, text="▶" if state == "paused" else "⏸")
        self.c.itemconfigure(self.btn_stop, state=buttons)
        self.c.configure(cursor="hand2" if self._click else "fleur")
        self.win.deiconify()
        self.win.lift()

    def set_text(self, text: str):
        self.c.itemconfigure(self.text, text=text)

    def pulse(self):
        if self.state == "recording":
            self._pulse_on = not self._pulse_on
            self.c.itemconfigure(self.dot, fill=RED if self._pulse_on else RED_DIM)

    def hide(self):
        self.state, self._click = "hidden", None
        self.win.withdraw()

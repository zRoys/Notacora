"""Píldora flotante y notas rápidas.

Estados de la píldora: idle (botón "Grabar", solo en modo manual), recording, paused,
processing, done (clic para abrir la nota) y error. Clic derecho: menú.
"""
from __future__ import annotations

import tkinter as tk

from .theme import C, BOLD, FONT, ICONS, SMALL, SYMBOLS, px, reduced_motion, title_bar

KEY = "#010203"  # color que se vuelve transparente (solo Windows)
W, W_IDLE, H = 348, 150, 44
CLICK_SLOP = 4  # px: si el puntero se mueve más, es un arrastre y no un clic
TIPS = {"note": "Escribir apuntes", "more": "Más opciones", "meter": "Arriba, tu voz. Abajo, los demás.", "pause": "Pausar", "resume": "Reanudar", "stop": "Terminar y crear la nota"}


def recording_label(failed: set[str], paused: bool, silent_mic: bool = False) -> str:
    """Texto durante la grabación; avisa si falló una pista ("me" = micrófono, "others" = sistema)."""
    if "me" in failed:
        return "⚠ Sin tu voz"
    if "others" in failed:
        return "⚠ Solo tu voz"
    if paused:
        return "En pausa"
    return "⚠ Mic mudo" if silent_mic else "Grabando"


def clamp(x: int, y: int, w: int, h: int, screen: tuple[int, int, int, int]) -> tuple[int, int]:
    """Mantiene la ventana dentro de la pantalla (p. ej. si se desconectó el monitor donde estaba)."""
    sx, sy, sw, sh = screen
    return max(sx, min(x, sx + sw - w)), max(sy, min(y, sy + sh - h))


def screen_area(win: tk.Misc) -> tuple[int, int, int, int]:
    return win.winfo_vrootx(), win.winfo_vrooty(), win.winfo_vrootwidth(), win.winfo_vrootheight()


class Pill:
    def __init__(self, root: tk.Tk, on_pause, on_stop, on_record=None, on_note=None, on_menu=None,
                 position: list | None = None, on_moved=None):
        """`on_menu(menu)` rellena el menú del clic derecho; `position` = [borde derecho, y] guardado."""
        self.on_record, self.on_menu, self.on_moved = on_record, on_menu, on_moved
        self.root = root
        self.win = tk.Toplevel(root)
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.rounded = False
        try:
            self.win.attributes("-transparentcolor", KEY)
            self.rounded = True
        except tk.TclError:  # Linux/macOS: ventana rectangular
            pass
        self.outer = KEY if self.rounded else C.PANEL
        self.win.configure(bg=self.outer)
        self.w, self.h = px(W), px(H)
        try:
            right, y = int(position[0]), int(position[1])
        except (TypeError, ValueError, IndexError):
            right, y = self.win.winfo_screenwidth() - px(24), px(24)
        self.x, self.y = clamp(right - self.w, y, self.w, self.h, screen_area(self.win))
        self.win.geometry(f"{self.w}x{self.h}+{self.x}+{self.y}")
        c = self.c = tk.Canvas(self.win, width=self.w, height=self.h, bg=self.outer, highlightthickness=0)
        c.pack()
        self._draw_bg()
        mid = self.h // 2
        self.dot = c.create_oval(px(14), px(15), px(28), px(29), fill=C.RED, outline="")
        self.text = c.create_text(px(38), mid, anchor="w", fill=C.FG, font=FONT, text="")
        # Niveles: arriba tu micrófono, abajo el audio de los demás.
        self.meters = {}
        for name, y, color in (("me", px(30), C.GREEN), ("others", px(35), C.BLUE)):
            c.create_rectangle(px(39), y, px(39 + 100), y + px(3), fill=C.LINE, outline="", tags="meter")
            self.meters[name] = c.create_rectangle(px(39), y, px(39), y + px(3), fill=color, outline="", tags="meter")
        self.buttons = {}
        self._tip = None
        for name, symbol, offset, fn in (("note", ICONS["note"], 144, on_note), ("pause", ICONS["pause"], 104, on_pause),
                                         ("stop", ICONS["stop"], 64, on_stop), ("more", ICONS["more"], 24, None)):
            # Zona de clic mayor que el símbolo: es fácil fallar en plena reunión.
            x = self.w - px(offset)
            # "live": solo durante la grabación. El menú (more) está siempre: sin él, en pantalla táctil no se llega.
            tag, group = f"btn-{name}", "always" if name == "more" else "live"
            right = self.w - self.h // 2 if name == "more" else x + px(18)
            c.create_rectangle(x - px(18), px(2), right, self.h - px(2), fill=C.PANEL, outline="",
                               tags=(tag, "btn", group))
            if name == "more":  # el último llega al borde: su zona de clic sigue la curva para no taparlo
                c.create_oval(self.w - self.h + px(2), px(2), self.w - px(2), self.h - px(2), fill=C.PANEL, outline="",
                              tags=(tag, "btn", group))
            self.buttons[name] = c.create_text(x, mid, fill=C.FG, font=SYMBOLS, text=symbol, tags=(tag, "btn", group))
            c.tag_bind(tag, "<ButtonRelease-1>",
                       lambda e, fn=fn or self._popup, menu=fn is None: self._moved or (fn(e) if menu else fn()))
            c.tag_bind(tag, "<Enter>", lambda e, n=name: self._hover(n, True))
            c.tag_bind(tag, "<Leave>", lambda e, n=name: self._hover(n, False))
        c.tag_bind("meter", "<Enter>", lambda e: self._show_tip("meter"))
        c.tag_bind("meter", "<Leave>", lambda e: self._hide_tip())
        self._still = reduced_motion()
        self._on_button = False
        c.bind("<ButtonPress-1>", self._press)
        c.bind("<B1-Motion>", self._drag)
        c.bind("<ButtonRelease-1>", self._release)
        c.bind("<Button-3>", self._popup)          # clic derecho (Windows/Linux)
        c.bind("<Control-Button-1>", self._popup)  # alternativa sin botón derecho
        self._click = None
        self._moved = False
        self._pulse_on = True
        self.state = "hidden"

    # ------------------------------------------------------------ dibujo
    def _draw_bg(self):
        c, w, h = self.c, self.w, self.h
        c.delete("bg")
        if self.rounded:
            # Relleno y, debajo, el borde: sin él, una píldora clara se pierde sobre un documento blanco.
            for part, m, color in (("fill", px(1), C.PANEL), ("border", 0, C.CONTROL)):
                look = {"fill": color, "outline": color, "tags": ("bg", part)}
                for x in (m, w - h + m):
                    c.create_oval(x, m, x + h - 2 * m - 1, h - m - 1, **look)
                c.create_rectangle(h // 2, m, w - h // 2, h - m - 1, **look)
                c.tag_lower(part)

    def _resize(self, w: int):
        if w == self.w:
            return
        self.c.move("btn-more", w - self.w, 0)
        right = self.x + self.w  # conserva el borde derecho donde el usuario la dejó
        self.w = w
        self.c.configure(width=w)
        self._draw_bg()
        self.x, self.y = clamp(right - w, self.y, w, self.h, screen_area(self.win))
        self.win.geometry(f"{w}x{self.h}+{self.x}+{self.y}")

    def _hover(self, name: str, inside: bool):
        self.c.itemconfigure(self.buttons[name], fill=(C.RED if name == "stop" else C.ACCENT) if inside else C.FG)
        self._hide_tip()
        if inside:
            self._show_tip("resume" if name == "pause" and self.state == "paused" else name)

    def _hide_tip(self):
        if self._tip:
            self._tip.destroy()
            self._tip = None

    def _show_tip(self, key: str):
        self._hide_tip()
        if key:
            self._tip = t = tk.Toplevel(self.win)
            t.overrideredirect(True)
            t.attributes("-topmost", True)
            tk.Label(t, text=TIPS[key], bg=C.FIELD, fg=C.FG, font=SMALL, padx=px(8), pady=px(3)).pack()
            t.update_idletasks()
            w, h = t.winfo_reqwidth(), t.winfo_reqheight()
            x, y = clamp(self.x + self.w - w, self.y + self.h + px(6), w, h, screen_area(self.win))
            t.geometry(f"+{x}+{y if y >= self.y + self.h else self.y - h - px(6)}")

    # ----------------------------------------------------------- ratón
    def _press(self, e):
        self._dx, self._dy, self._moved = e.x, e.y, False
        self._on_button = any("btn" in self.c.gettags(i) for i in self.c.find_overlapping(e.x, e.y, e.x, e.y))

    def _drag(self, e):
        if abs(e.x - self._dx) > CLICK_SLOP or abs(e.y - self._dy) > CLICK_SLOP:
            self._moved = True
        if self._moved:
            self.x, self.y = self.x + e.x - self._dx, self.y + e.y - self._dy
            self.win.geometry(f"+{self.x}+{self.y}")

    def _release(self, e):
        if self._moved:
            if self.on_moved:
                self.on_moved([self.x + self.w, self.y])
        elif self._click and not self._on_button and not (e.state & 0x0004):  # sin Ctrl (eso abre el menú)
            self._click()

    def _popup(self, e):
        if not self.on_menu:
            return
        menu = tk.Menu(self.win, tearoff=0)
        self.on_menu(menu)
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
        self._resize(px(W_IDLE if state == "idle" else W))
        color = {"idle": C.RED, "recording": C.RED, "paused": C.GRAY, "processing": C.AMBER,
                 "done": C.GREEN, "error": C.RED}[state]
        live = state in ("recording", "paused")
        c = self.c
        c.itemconfigure(self.dot, fill=color)
        c.itemconfigure(self.text, text=text, fill=C.MUTED if state == "paused" else C.FG)
        c.coords(self.text, px(38), px(17) if live else self.h // 2)
        c.itemconfigure("live", state="normal" if live else "hidden")
        c.itemconfigure("meter", state="normal" if live else "hidden")
        c.itemconfigure(self.buttons["pause"], text=ICONS["resume" if state == "paused" else "pause"])
        c.configure(cursor="hand2" if self._click else "")
        self.set_levels(0, 0)
        self._hide_tip()
        self.win.deiconify()
        self.win.lift()

    def set_text(self, text: str):
        self.c.itemconfigure(self.text, text=text)

    def set_levels(self, me: float, others: float):
        for name, v in (("me", me), ("others", others)):
            x0, y0, _, y1 = self.c.coords(self.meters[name])
            self.c.coords(self.meters[name], x0, y0, x0 + px(100) * v, y1)

    def text_shown(self) -> str:
        return self.c.itemcget(self.text, "text")

    def click_action(self):
        return self._click

    def destroy(self):
        self._hide_tip()
        self.win.destroy()

    def pulse(self):
        if self.state == "recording" and not self._still:
            self._pulse_on = not self._pulse_on
            self.c.itemconfigure(self.dot, fill=C.RED if self._pulse_on else C.RED_DIM)

    def hide(self):
        self.state, self._click = "hidden", None
        self.win.withdraw()


class QuickNotes:
    """Ventanita para escribir durante la reunión. Se guarda sola mientras escribes."""

    HELP = "Notacora lo completará con lo que se diga. Se guarda solo; Esc para ocultar."
    FAILED = "No se pudo guardar. Notacora lo sigue intentando; copia el texto por si acaso."

    LOST = "No se pudieron guardar estos apuntes y no saldrán en la nota. Copia el texto."

    def __init__(self, root: tk.Tk, pill: Pill, on_save):
        """`on_save(texto)` devuelve si se pudo guardar."""
        self.on_save, self.pill = on_save, pill
        self._job, self._saved = None, ""
        w = self.win = tk.Toplevel(root, bg=C.BG)
        w.withdraw()
        w.title("Mis apuntes")
        w.attributes("-topmost", True)
        w.protocol("WM_DELETE_WINDOW", self.hide)
        w.bind("<Escape>", lambda e: self.hide())
        tk.Label(w, text="Escribe lo importante", bg=C.BG, fg=C.FG, font=BOLD, anchor="w").pack(
            fill="x", padx=px(12), pady=(px(10), 0))
        self.help = tk.Label(w, text=self.HELP, bg=C.BG, fg=C.MUTED, font=SMALL, anchor="w", justify="left",
                             wraplength=px(320))
        self.help.pack(fill="x", padx=px(12))
        self.box = tk.Text(w, width=1, height=1, bg=C.FIELD, fg=C.FG, insertbackground=C.FG, relief="flat", font=FONT,
                           wrap="word", padx=px(10), pady=px(8), undo=True, spacing2=px(4), spacing3=px(4),
                           highlightthickness=px(2), highlightbackground=C.BG, highlightcolor=C.ACCENT)
        self.box.bind("<Tab>", lambda e: (self.box.tk_focusNext().focus_set(), "break")[1])
        self.box.pack(fill="both", expand=True, padx=px(12), pady=px(10))
        self.box.bind("<<Modified>>", self._modified)
        title_bar(w)

    def _modified(self, _e=None):
        if self.box.edit_modified():
            self.box.edit_modified(False)
            if self._job:
                self.win.after_cancel(self._job)
            self._job = self.win.after(400, self.flush)

    def text(self) -> str:
        return self.box.get("1.0", "end-1c")

    def flush(self) -> bool:
        """Guarda si hay cambios, sin depender de que el evento de edición haya llegado."""
        if self._job:
            self.win.after_cancel(self._job)
            self._job = None
        text = self.text()
        if text == self._saved:
            return True
        ok = self.on_save(text)
        if ok:
            self._saved = text
        else:
            self._job = self.win.after(3000, self.flush)
        self.help.configure(text=self.HELP if ok else self.FAILED, fg=C.MUTED if ok else C.RED)
        return ok

    def reset(self, save: bool = True):
        """Guarda lo que falte y vacía el cuadro para la siguiente reunión.

        Si no se puede guardar, el texto se queda a la vista: es la única copia.
        """
        saved = not save or self.flush()
        if self._job:
            self.win.after_cancel(self._job)
            self._job = None
        if not saved:
            self.help.configure(text=self.LOST, fg=C.RED)
            self.win.deiconify()
            self.win.lift()
            return
        self.help.configure(text=self.HELP, fg=C.MUTED)
        self.box.delete("1.0", "end")
        self.box.edit_reset()
        self._saved = ""
        self.hide()

    def restore(self, old: QuickNotes):
        """Continúa donde estaba la ventana anterior (al cambiar de tema)."""
        self.box.insert("1.0", old.text())
        self._saved = old._saved
        if old.win.state() == "normal":
            self.toggle()

    def destroy(self):
        if self._job:
            self.win.after_cancel(self._job)
        self.win.destroy()

    def toggle(self):
        if self.win.state() == "normal":
            self.hide()
            return
        p, w, h = self.pill, px(350), px(260)
        x, y = clamp(p.x + p.w - w, p.y + p.h + px(8), w, h + px(40), screen_area(self.win))
        self.win.geometry(f"{w}x{h}+{x}+{y}")
        self.win.deiconify()
        self.win.lift()
        self.win.focus_force()
        self.box.focus_set()

    def hide(self):
        self.win.withdraw()

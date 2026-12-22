"""Colores, fuentes y escala compartidos por la píldora y las ventanas."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from .config import IS_WIN

BG, PANEL, FIELD, LINE = "#1e1f22", "#26282c", "#313338", "#3f4248"
SELECTED = "#1f4a47"  # fila o texto seleccionado: turquesa apagado
CONTROL = "#81868f"  # borde de campos y casillas: 3:1 o más sobre BG, PANEL y FIELD
FG, MUTED, DISABLED = "#f2f2f2", "#a3a9b1", "#8c9199"
# Turquesa = acción, selección y foco; nunca decoración. El rojo queda reservado para grabar y para borrar.
ACCENT, ACTION, ACTION_HOVER = "#2dd4bf", "#0f766e", "#115e59"
BLUE = "#6ea8fe"
RED, RED_DIM, AMBER, GREEN, GRAY = "#ff4d4f", "#8f2b2c", "#f5a623", "#34c759", "#7a7a7a"
RED_BTN, RED_HOVER = "#d9363e", "#b92b33"  # rojo con contraste suficiente para texto blanco
FAMILY = "Segoe UI" if IS_WIN else "DejaVu Sans"
FONT = (FAMILY, 10)
SMALL = (FAMILY, 9)
BOLD = (FAMILY, 10, "bold")
# Iconos: en Windows, la fuente de iconos del sistema; en Linux, símbolos de DejaVu.
SYMBOLS = ("Segoe MDL2 Assets", 11) if IS_WIN else ("DejaVu Sans", 12)
ICONS = ({"note": "\ue70f", "pause": "\ue769", "resume": "\ue768", "stop": "\ue71a", "more": "\ue712"} if IS_WIN else
         {"note": "✎", "pause": "⏸", "resume": "▶", "stop": "⏹", "more": "⋯"})

_scale = 1.0


def enable_hidpi() -> None:
    """Sin esto Windows estira la ventana y el texto se ve borroso en pantallas al 125 % o más."""
    if IS_WIN:
        import ctypes

        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass


def reduced_motion() -> bool:
    """¿El usuario desactivó las animaciones en Windows?"""
    if IS_WIN:
        import ctypes

        on = ctypes.c_int(1)
        if ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0):  # SPI_GETCLIENTAREAANIMATION
            return not on.value
    return False


def init(root: tk.Tk) -> None:
    global _scale
    _scale = max(1.0, root.winfo_fpixels("1i") / 96)
    st = ttk.Style(root)
    st.theme_use("clam")  # el único tema que deja cambiar todos los colores en Windows
    st.configure(".", background=BG, foreground=FG, fieldbackground=FIELD, font=FONT, bordercolor=CONTROL,
                 lightcolor=BG, darkcolor=BG, troughcolor=BG, focuscolor=ACCENT)
    st.configure("Treeview", background=PANEL, fieldbackground=PANEL, foreground=FG, rowheight=px(52),
                 borderwidth=0, relief="flat")
    st.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
    st.map("Treeview", background=[("selected", SELECTED)], foreground=[("selected", FG)])
    st.configure("TCombobox", arrowcolor=FG, arrowsize=px(14), padding=px(7), background=FIELD, selectbackground=FIELD,
                 selectforeground=FG)
    st.map("TCombobox", fieldbackground=[("readonly", FIELD)], foreground=[("disabled", MUTED), ("readonly", FG)])
    st.configure("TEntry", padding=px(8), insertcolor=FG)
    for name in ("TEntry", "TCombobox"):  # foco: borde turquesa de 2 px
        st.map(name, bordercolor=[("focus", ACCENT)], lightcolor=[("focus", ACCENT)], darkcolor=[("focus", ACCENT)])
    for bar, color in (("me", GREEN), ("others", BLUE), ("work", AMBER)):
        st.configure(f"{bar}.Horizontal.TProgressbar", background=color, troughcolor=FIELD, bordercolor=FIELD,
                     lightcolor=color, darkcolor=color, thickness=px(6))
    st.configure("TCheckbutton", indicatorbackground=FIELD, indicatorforeground=FG, indicatorsize=px(14),
                 indicatormargin=(0, 0, px(8), 0))
    st.map("TCheckbutton", background=[("active", BG), ("focus", FIELD)], indicatorbackground=[("selected", ACTION)])
    st.map("TCheckbutton", foreground=[("disabled", DISABLED)])
    st.configure("TScrollbar", background=LINE, bordercolor=LINE, arrowcolor=MUTED, gripcount=0, arrowsize=px(12))
    st.map("TScrollbar", background=[("disabled", BG), ("active", GRAY)])
    for opt, val in (("background", FIELD), ("foreground", FG), ("selectBackground", SELECTED),
                     ("selectForeground", FG)):
        root.option_add(f"*TCombobox*Listbox.{opt}", val)


def px(n: float) -> int:
    return round(n * _scale)


def _focus_ring(b: tk.Button) -> None:
    """Marco de foco propio: Windows ignora `highlightcolor` en los botones y deja un punteado casi invisible."""
    color = FG if b["bg"] in (RED_BTN, ACTION) else ACCENT  # que contraste también sobre los botones de color
    sides = [tk.Frame(b, bg=color) for _ in range(4)]
    t = px(2)
    spots = ({"relwidth": 1, "height": t}, {"rely": 1, "anchor": "sw", "relwidth": 1, "height": t},
             {"relheight": 1, "width": t}, {"relx": 1, "anchor": "ne", "relheight": 1, "width": t})
    b.bind("<FocusIn>", lambda e: [f.place(**s) for f, s in zip(sides, spots)], add="+")
    b.bind("<FocusOut>", lambda e: [f.place_forget() for f in sides], add="+")


def button(parent, text: str, command, kind: str = "", **kw) -> tk.Button:
    """`kind`: "record" (rojo: grabar o borrar), "primary" (acción principal) o "" (secundario)."""
    bg, hover = {"record": (RED_BTN, RED_HOVER), "primary": (ACTION, ACTION_HOVER)}.get(kind, (FIELD, LINE))
    b = tk.Button(parent, text=text, command=command, bg=bg, fg="white" if kind else FG, relief="flat", bd=0,
                  activebackground=hover, activeforeground="white", disabledforeground=DISABLED,
                  font=BOLD if kind else FONT, padx=px(12), pady=px(8), highlightthickness=0, cursor="hand2", **kw)
    _focus_ring(b)
    b.bind("<Return>", lambda e: b.invoke())  # Tk solo activa los botones con Espacio
    b.bind("<Enter>", lambda e: b["state"] == "normal" and b.configure(bg=hover), add="+")
    b.bind("<Leave>", lambda e: b.configure(bg=bg), add="+")
    return b

"""Colores, fuentes y escala compartidos por la píldora y las ventanas."""
from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import ttk
from types import SimpleNamespace

from .config import IS_WIN

ICON = Path(__file__).resolve().parents[1] / "assets" / "escriba.ico"

LOGO = (0.40, 0.76, 0.36, 1.0, 0.60, 0.42)  # la onda de voz: alto de cada barra

# Qué es cada color:
#   BG fondo · HEAD cabecera y píldora · PANEL lista y franja de estado · FIELD campos · SOFT botón secundario
#   LINE separadores · CONTROL borde de campos · ACTION botón principal · ACCENT foco · SELECTED selección
# El rojo queda reservado para grabar, errores y borrar. tests/test_theme.py comprueba el contraste de todas.
_LIGHT = {"dark": False, "BG": "#ffffff", "FIELD": "#ffffff", "HIT": "#ffe58a", "RED": "#c62828", "RED_DIM": "#f0a9ab",
          "RED_BTN": "#d0323a", "RED_HOVER": "#b1252d", "AMBER": "#8a5300", "GREEN": "#15803d", "BLUE": "#2563c9",
          "GRAY": "#6f7a74"}
_DARK = {"dark": True, "HIT": "#6b5514", "RED": "#ff6163", "RED_DIM": "#8f2b2c", "RED_BTN": "#d9363e",
         "RED_HOVER": "#b92b33", "AMBER": "#f5a623", "GREEN": "#34c759", "BLUE": "#6ea8fe", "GRAY": "#7a7a7a"}
DEFAULT = "oscuro"
PALETTES = {
    "verde": {**_LIGHT, "name": "Verde claro", "HEAD": "#d3f0dc", "PANEL": "#eefaf1", "SOFT": "#dcf2e2",
              "LINE": "#b9dfc5", "CONTROL": "#5f8a6d", "SELECTED": "#bfe8cb", "FG": "#14281b", "MUTED": "#47604f",
              "DISABLED": "#6b8473", "ACCENT": "#15803d", "ACTION": "#15803d", "ACTION_HOVER": "#116632"},
    "cielo": {**_LIGHT, "name": "Azul cielo", "HEAD": "#d6e9fb", "PANEL": "#eff7fe", "SOFT": "#dfeefb",
              "LINE": "#bcd8f0", "CONTROL": "#5b83a8", "SELECTED": "#c3dff7", "FG": "#13263a", "MUTED": "#455d75",
              "DISABLED": "#69809a", "ACCENT": "#1d64b8", "ACTION": "#1d64b8", "ACTION_HOVER": "#174f92"},
    "lavanda": {**_LIGHT, "name": "Lavanda", "HEAD": "#e7dffa", "PANEL": "#f7f4fe", "SOFT": "#ebe4fb",
                "LINE": "#d3c6f0", "CONTROL": "#8573ac", "SELECTED": "#dccff7", "FG": "#241a3a", "MUTED": "#5b4f75",
                "DISABLED": "#7d7196", "ACCENT": "#6d3fc0", "ACTION": "#6d3fc0", "ACTION_HOVER": "#56309b"},
    "durazno": {**_LIGHT, "name": "Durazno", "HEAD": "#fde3d3", "PANEL": "#fff6f0", "SOFT": "#fce9dd",
                "LINE": "#f2cdb6", "CONTROL": "#a87758", "SELECTED": "#fbd5bd", "FG": "#33201a", "MUTED": "#6f5244",
                "DISABLED": "#8f7161", "ACCENT": "#a8480f", "ACTION": "#a8480f", "ACTION_HOVER": "#87390b"},
    "bosque": {**_DARK, "name": "Verde oscuro", "BG": "#14201a", "HEAD": "#1a2a21", "PANEL": "#1a2a21",
               "FIELD": "#25392d", "SOFT": "#25392d", "LINE": "#35503f", "CONTROL": "#7d9a88", "SELECTED": "#24563a",
               "FG": "#eef7f1", "MUTED": "#a5bbae", "DISABLED": "#87a092", "ACCENT": "#4ade80", "ACTION": "#15803d",
               "ACTION_HOVER": "#116632"},
    "oscuro": {**_DARK, "name": "Oscuro", "BG": "#101216", "HEAD": "#101216", "PANEL": "#17191e",
               "FIELD": "#1e2127", "SOFT": "#1e2127", "LINE": "#2a2d33", "CONTROL": "#727883", "SELECTED": "#24382f",
               "FG": "#f2f3f5", "MUTED": "#a0a6b0", "DISABLED": "#7f8590", "ACCENT": "#78e5aa", "ACTION": "#1b7a4b",
               "ACTION_HOVER": "#16643d", "GREEN": "#78e5aa", "RED": "#f04444", "RED_BTN": "#f04444", "RED_HOVER": "#cf3030"},
}
C = SimpleNamespace(**PALETTES[DEFAULT])  # la paleta en uso; se lee al dibujar, nunca se copia


def use(key: str | None) -> None:
    C.__dict__.update(PALETTES.get(key, PALETTES[DEFAULT]))


FAMILY = "Segoe UI" if IS_WIN else "DejaVu Sans"
FONT = (FAMILY, 10)
SMALL = (FAMILY, 9)
BOLD = (FAMILY, 10, "bold")
# Iconos: en Windows, la fuente de iconos del sistema; en Linux, símbolos de DejaVu.
SYMBOLS = ("Segoe MDL2 Assets", 11) if IS_WIN else ("DejaVu Sans", 12)
ICONS = ({"note": "\ue70f", "pause": "\ue769", "resume": "\ue768", "stop": "\ue71a", "more": "\ue712"} if IS_WIN else
         {"note": "✎", "pause": "⏸", "resume": "▶", "stop": "⏹", "more": "⋯"})

# Los de la ventana, de la misma fuente. Sin ella (Linux) los botones llevan solo su texto.
GLYPHS = {"settings": "\ue713", "types": "\ue9e9", "copy": "\ue8c8", "edit": "\ue70f", "file": "\ue8e5", "redo": "\ue72c",
          "search": "\ue721", "filter": "\ue71c", "folder": "\ued25", "date": "\ue787", "time": "\ue823", "duration": "\ue916",
          "app": "\ue7f4", "people": "\ue716", "summary": "\ue8fd", "actions": "\ue73a", "decisions": "\ue8fb",
          "questions": "\ue897", "mine": "\ue70f", "transcript": "\ue8bd"}
_icons: dict[tuple, tk.PhotoImage] = {}

_scale = 1.0


def icon(name: str, color: str, size: int = 14) -> tk.PhotoImage | str:
    """Icono como imagen, para ponerlo junto a un texto. "" si no se puede dibujar."""
    key = (name, color, size)
    if key not in _icons and IS_WIN:
        import io

        try:
            from PIL import Image, ImageDraw, ImageFont  # ya se usa para el icono junto al reloj

            side = px(size)
            image = Image.new("RGBA", (side, side), color + "00")
            ImageDraw.Draw(image).text((side / 2, side / 2), GLYPHS[name], color, ImageFont.truetype("segmdl2.ttf", side), "mm")
            data = io.BytesIO()
            image.save(data, "PNG")
            _icons[key] = tk.PhotoImage(data=data.getvalue())
        except (ImportError, OSError):
            _icons[key] = ""
    return _icons.get(key, "")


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
    _icons.clear()
    _scale = max(1.0, root.winfo_fpixels("1i") / 96)
    if IS_WIN and ICON.exists():
        import ctypes

        # Identidad propia: la barra de tareas muestra Notacora en vez de agruparlo con Python.
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Escriba")
        root.iconbitmap(default=str(ICON))
    st = ttk.Style(root)
    st.theme_use("clam")  # el único tema que deja cambiar todos los colores en Windows
    st.configure(".", background=C.BG, foreground=C.FG, fieldbackground=C.FIELD, font=FONT, bordercolor=C.CONTROL,
                 lightcolor=C.BG, darkcolor=C.BG, troughcolor=C.BG, focuscolor=C.ACCENT)
    st.configure("Treeview", background=C.PANEL, fieldbackground=C.PANEL, foreground=C.FG, rowheight=px(52),
                 borderwidth=0, relief="flat")
    st.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
    st.map("Treeview", background=[("selected", C.SELECTED)], foreground=[("selected", C.FG)])
    st.configure("TCombobox", arrowcolor=C.FG, arrowsize=px(14), padding=px(7), background=C.FIELD, selectbackground=C.FIELD,
                 selectforeground=C.FG)
    st.map("TCombobox", fieldbackground=[("readonly", C.FIELD)], foreground=[("disabled", C.MUTED), ("readonly", C.FG)])
    st.configure("TEntry", padding=px(8), insertcolor=C.FG)
    for name in ("TEntry", "TCombobox"):  # foco: borde de color de 2 px
        st.map(name, bordercolor=[("focus", C.ACCENT)], lightcolor=[("focus", C.ACCENT)], darkcolor=[("focus", C.ACCENT)])
    for bar, color in (("me", C.GREEN), ("others", C.BLUE), ("work", C.AMBER)):
        st.configure(f"{bar}.Horizontal.TProgressbar", background=color, troughcolor=C.LINE, bordercolor=C.LINE,
                     lightcolor=color, darkcolor=color, thickness=px(6))
    st.configure("TCheckbutton", indicatorbackground=C.FIELD, indicatorforeground=C.FG, upperbordercolor=C.CONTROL,
                 lowerbordercolor=C.CONTROL, indicatorsize=px(14),
                 indicatormargin=(0, 0, px(8), 0))
    st.map("TCheckbutton", background=[("active", C.BG), ("focus", C.SOFT)], indicatorbackground=[("selected", C.ACTION)],
           indicatorforeground=[("selected", "white")])
    st.map("TCheckbutton", foreground=[("disabled", C.DISABLED)])
    st.layout("Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
        ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])  # fina y sin flechas
    st.configure("TScrollbar", background=C.CONTROL, bordercolor=C.BG, lightcolor=C.CONTROL, darkcolor=C.CONTROL, gripcount=0,
                 arrowsize=px(8))
    st.map("TScrollbar", background=[("active", C.MUTED)])
    st.configure("Search.TEntry", padding=(px(30), px(7), px(8), px(7)))
    for opt, val in (("background", C.FIELD), ("foreground", C.FG), ("selectBackground", C.SELECTED),
                     ("selectForeground", C.FG)):
        root.option_add(f"*TCombobox*Listbox.{opt}", val)


def title_bar(win: tk.Toplevel) -> None:
    """La barra de título con los colores del tema (Windows 11; en versiones anteriores no cambia nada)."""
    if not IS_WIN:
        return
    import ctypes

    win.update_idletasks()
    hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
    colorref = lambda c: int(c[5:7] + c[3:5] + c[1:3], 16)  # noqa: E731  (Windows usa BGR)
    for attribute, value in ((20, int(C.dark)), (35, colorref(C.HEAD)), (36, colorref(C.FG))):  # oscuro, fondo, texto
        number = ctypes.c_int(value)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), attribute, ctypes.byref(number), 4)


def px(n: float) -> int:
    return round(n * _scale)


def _focus_ring(b: tk.Button) -> None:
    """Marco de foco propio: Windows ignora `highlightcolor` en los botones y deja un punteado casi invisible."""
    color = "white" if b["bg"] in (C.RED_BTN, C.ACTION) else C.ACCENT  # que contraste también sobre los botones de color
    sides = [tk.Frame(b, bg=color) for _ in range(4)]
    t = px(2)
    spots = ({"relwidth": 1, "height": t}, {"rely": 1, "anchor": "sw", "relwidth": 1, "height": t},
             {"relheight": 1, "width": t}, {"relx": 1, "anchor": "ne", "relheight": 1, "width": t})
    b.bind("<FocusIn>", lambda e: [f.place(**s) for f, s in zip(sides, spots)], add="+")
    b.bind("<FocusOut>", lambda e: [f.place_forget() for f in sides], add="+")


def button(parent, text: str, command, kind: str = "", glyph: str = "", **kw) -> tk.Button:
    """`kind`: "record" (rojo: grabar o borrar), "primary" (acción principal), "" (secundario), "small" (secundario
    y discreto) o "flat" (sin fondo). `glyph`: nombre de un icono de GLYPHS."""
    plain = C.SOFT if parent["bg"] == C.BG else C.FIELD  # que destaque sobre cualquier fondo
    bg, hover = {"record": (C.RED_BTN, C.RED_HOVER), "primary": (C.ACTION, C.ACTION_HOVER),
                 "flat": (parent["bg"], C.LINE)}.get(kind, (plain, C.LINE))
    strong = kind in ("record", "primary")
    if glyph and (image := icon(glyph, C.FG)):
        kw = {"image": image, "compound": "left", "text": text, **({} if text else {"width": px(34)}), **kw}
    else:
        kw["text"] = text
    b = tk.Button(parent, command=command, bg=bg, fg="white" if strong else C.FG, relief="flat", bd=0,
                  activebackground=hover, activeforeground="white" if strong else C.FG, disabledforeground=C.DISABLED,
                  font=BOLD if strong else SMALL if kind == "small" else FONT, padx=px(9 if kind == "small" else 12),
                  pady=px(4 if kind == "small" else 7), highlightthickness=0, cursor="hand2", **kw)
    _focus_ring(b)
    b.bind("<Return>", lambda e: b.invoke())  # Tk solo activa los botones con Espacio
    b.bind("<Enter>", lambda e: b["state"] == "normal" and b.configure(bg=hover), add="+")
    b.bind("<Leave>", lambda e: b.configure(bg=bg), add="+")
    return b


def logo(parent, height: int = 22) -> tk.Canvas:
    """La onda del logo, con el color de acento del tema."""
    h, bar, step = px(height), px(3), px(5)
    c = tk.Canvas(parent, width=step * (len(LOGO) - 1) + bar + 2, height=h, bg=parent["bg"], highlightthickness=0)
    for i, part in enumerate(LOGO):
        x, half = i * step + bar / 2 + 1, (h * part - bar) / 2
        c.create_line(x, h / 2 - half, x, h / 2 + half, width=bar, capstyle="round", fill=C.ACCENT)
    return c


def text_box(parent, height: int) -> tk.Text:
    """Campo de varias líneas con barra; se coloca con `.master`."""
    box = tk.Frame(parent, bg=C.BG)
    t = tk.Text(box, height=height, width=10, wrap="word", undo=True, bg=C.FIELD, fg=C.FG, insertbackground=C.FG,
                selectbackground=C.SELECTED, selectforeground=C.FG, relief="flat", font=FONT, padx=px(8), pady=px(6),
                highlightthickness=1, highlightbackground=C.CONTROL, highlightcolor=C.ACCENT)
    bar = ttk.Scrollbar(box, command=t.yview)
    t.configure(yscrollcommand=bar.set)
    bar.pack(side="right", fill="y")
    t.pack(side="left", fill="both", expand=True)

    def leave(e):  # Tab pasa al campo siguiente, como en el resto del formulario
        (e.widget.tk_focusPrev() if e.state & 1 else e.widget.tk_focusNext()).focus_set()
        return "break"

    t.bind("<Tab>", leave)
    t.bind("<Shift-Tab>", leave)
    return t

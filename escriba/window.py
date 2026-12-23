"""Ventana principal: grabar, buscar y leer notas, y ajustes."""
from __future__ import annotations

import datetime as dt
import re
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, font, messagebox, ttk

from . import autostart, config, library, model_dialog, notes, templates, theme, types_dialog
from .config import get_logger
from .theme import C, BOLD, FAMILY, FONT, SMALL, button, px, title_bar

log = get_logger("window")
MEASURE = 72  # caracteres por línea como máximo: más ancho cansa al leer

MONTHS = "ene feb mar abr may jun jul ago sep oct nov dic".split()
LANGUAGES = {"Detectar automáticamente": None, "Español": "es", "Inglés": "en", "Portugués": "pt",
             "Francés": "fr", "Alemán": "de", "Italiano": "it"}
_BOLD = re.compile(r"\*\*(.+?)\*\*")


def when(start: dt.datetime, today: dt.date | None = None) -> str:
    today = today or dt.date.today()
    days = (today - start.date()).days
    day = {0: "Hoy", 1: "Ayer"}.get(days, f"{start.day} {MONTHS[start.month - 1]}")
    if days > 1 and start.year != today.year:
        day += f" {start.year}"
    return f"{day}, {start:%H:%M}"


def subtitle(n: library.Note) -> str:
    parts = [when(n.start)] + ([n.duration] if n.duration else [])
    if n.open_tasks:
        parts.append(f"{n.open_tasks} pendiente{'s' if n.open_tasks > 1 else ''}")
    return " · ".join(parts)


def fit(text: str, width: int, measure) -> str:
    """Recorta con "…" solo si no cabe. `measure(texto)` da el ancho."""
    if measure(text) <= width:
        return text
    while text and measure(text.rstrip() + "…") > width:
        text = text[:-1]
    return text.rstrip() + "…"


def confirm(parent: tk.Misc, title: str, message: str, action: str, keep: str) -> bool:
    """Pregunta con botones que dicen lo que hacen, en vez de Sí/No. Esc o cerrar = `keep`."""
    w = tk.Toplevel(parent, bg=C.BG, padx=px(22), pady=px(18))
    w.withdraw()
    w.title("Escriba")
    w.resizable(False, False)
    w.attributes("-topmost", True)  # la píldora también lo es: no debe taparla
    answer = []
    tk.Label(w, text=title, bg=C.BG, fg=C.FG, font=(FAMILY, 13, "bold"), anchor="w").pack(fill="x")
    tk.Label(w, text=message, bg=C.BG, fg=C.FG, font=FONT, anchor="w", justify="left", wraplength=px(360)).pack(
        fill="x", pady=(px(8), px(18)))
    foot = tk.Frame(w, bg=C.BG)
    foot.pack(anchor="e")
    safe = button(foot, keep, w.destroy)
    safe.pack(side="left", padx=px(8))
    button(foot, action, lambda: (answer.append(True), w.destroy()), "record").pack(side="left")
    w.bind("<Escape>", lambda e: w.destroy())
    w.update_idletasks()
    x = (w.winfo_screenwidth() - w.winfo_reqwidth()) // 2
    w.geometry(f"+{x}+{(w.winfo_screenheight() - w.winfo_reqheight()) // 3}")
    w.deiconify()
    w.lift()
    title_bar(w)
    w.wait_visibility()
    w.grab_set()
    safe.focus_force()  # ya visible, o Windows lo ignora. Así, Intro no borra nada por accidente
    w.wait_window()
    return bool(answer)


class MainWindow:
    def __init__(self, app):
        """`app`: ver escriba.app.App (manual_start, manual_stop, redo, open_settings, status, cfg…)."""
        self.app = app
        self.items: list[library.Note] = []
        self.shown: dict[str, library.Note] = {}
        self.note: library.Note | None = None
        self._search_job = None
        self._drawn: tuple | None = None  # lo que muestra ahora el lector
        w = self.win = tk.Toplevel(app.root, bg=C.BG)
        w.withdraw()
        w.title("Escriba")
        w.geometry(f"{px(960)}x{px(620)}")
        w.minsize(px(790), px(420))
        w.protocol("WM_DELETE_WINDOW", self.hide)
        w.bind("<Control-f>", lambda e: self.search.focus_set())
        w.bind("<Control-e>", lambda e: self._edit())
        w.bind("<F5>", lambda e: self.refresh())

        top = tk.Frame(w, bg=C.HEAD, padx=px(14), pady=px(12))
        top.pack(fill="x")
        self.btn_rec = button(top, "●  Grabar", self._record, "record", width=11)
        self.btn_rec.pack(side="left")
        tk.Label(top, text="Tipo de reunión", bg=C.HEAD, fg=C.MUTED, font=SMALL).pack(side="left", padx=(px(16), px(6)))
        self.type = ttk.Combobox(top, state="readonly", width=20, height=20, font=FONT)
        self.type.pack(side="left")
        self.type.bind("<<ComboboxSelected>>", self._type_changed)
        button(top, "Editar…", self.edit_types).pack(side="left", padx=(px(6), 0))
        button(top, "Ajustes", app.open_settings).pack(side="right")
        self.hint = tk.Label(top, bg=C.HEAD, fg=C.MUTED, font=SMALL, anchor="w")
        self.hint.pack(side="left", padx=px(16), fill="x", expand=True)
        self._build_strip(top)

        panes = self.panes = tk.PanedWindow(w, orient="horizontal", bg=C.LINE, bd=0, sashwidth=1)
        panes.pack(fill="both", expand=True)
        left = tk.Frame(panes, bg=C.PANEL)
        tk.Label(left, text="Buscar en tus notas", bg=C.PANEL, fg=C.MUTED, font=SMALL, anchor="w").pack(
            fill="x", padx=px(12), pady=(px(10), px(3)))
        self.query = tk.StringVar()
        self.search = ttk.Entry(left, textvariable=self.query, font=FONT)
        self.search.pack(fill="x", padx=px(12), pady=(0, px(10)))
        self.search.bind("<Escape>", lambda e: self._clear_search())
        self.search.bind("<Down>", lambda e: self.tree.focus_set())
        self.query.trace_add("write", self._typed)
        button(left, "Abrir carpeta de notas", app.open_folder).pack(side="bottom", fill="x", padx=px(12), pady=px(10))
        box = tk.Frame(left, bg=C.PANEL)
        box.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(box, show="tree", selectmode="browse")
        self.tree.column("#0", width=px(280))
        bar = ttk.Scrollbar(box, command=self.tree.yview)

        def scrolled(first, last):  # sin nada que desplazar, la barra solo estorba
            bar.set(first, last)
            if float(first) <= 0 and float(last) >= 1:
                bar.pack_forget()
            elif not bar.winfo_manager():
                bar.pack(side="right", fill="y", before=self.tree)

        self.tree.configure(yscrollcommand=scrolled)
        self._list_font = font.Font(root=w, font=FONT)
        self.tree.bind("<Configure>", lambda e: self._label_rows())
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self._selected)
        self.tree.bind("<Double-1>", lambda e: self._open())
        self.empty = tk.Frame(box, bg=C.PANEL)
        self.empty_text = tk.Label(self.empty, bg=C.PANEL, fg=C.MUTED, font=FONT, justify="center", wraplength=px(230))
        self.empty_text.pack()
        self.empty_clear = button(self.empty, "Borrar búsqueda", self._clear_search)
        panes.add(left, width=px(310), minsize=px(220))

        right = tk.Frame(panes, bg=C.BG)
        self.tools = tk.Frame(right, bg=C.BG)
        self.tools.pack(fill="x", padx=px(20), pady=(px(10), 0))
        self.btn_copy = button(self.tools, "Copiar", self._copy, width=9)  # ancho fijo: «Copiado ✓» no mueve el resto
        self.btn_edit = button(self.tools, "Editar", self._edit)
        self.btn_open = button(self.tools, "Abrir archivo", self._open)
        self.btn_redo = button(self.tools, "Rehacer resumen…", self._redo_menu)
        for b in (self.btn_copy, self.btn_edit, self.btn_open, self.btn_redo):
            b.pack(side="left", padx=(0, px(8)))
        self._build_welcome(right)
        body = self.reader = tk.Frame(right, bg=C.BG)
        body.pack(fill="both", expand=True, pady=(px(8), 0))
        self.view = v = tk.Text(body, bg=C.BG, fg=C.FG, relief="flat", wrap="word", font=(FAMILY, 11), padx=px(22),
                                pady=px(8), spacing1=px(3), spacing2=px(6), spacing3=px(4), cursor="arrow", state="disabled",
                                highlightthickness=px(2), highlightbackground=C.BG, highlightcolor=C.ACCENT, width=1, height=1, selectbackground=C.SELECTED)
        # El marco de foco es para quien usa el teclado: con el ratón solo distrae.
        v.bind("<Button-1>", lambda e: v.configure(highlightcolor=C.BG), add="+")
        v.bind("<FocusOut>", lambda e: v.configure(highlightcolor=C.ACCENT), add="+")
        bar2 = ttk.Scrollbar(body, command=v.yview)
        v.configure(yscrollcommand=bar2.set)
        bar2.pack(side="right", fill="y")
        v.pack(fill="both", expand=True)
        v.tag_configure("h1", font=(FAMILY, 16, "bold"), spacing3=px(6))
        v.tag_configure("h2", font=(FAMILY, 13, "bold"), spacing1=px(18))
        v.tag_configure("h3", font=(FAMILY, 11, "bold"), spacing1=px(8))
        v.tag_configure("b", font=(FAMILY, 11, "bold"))
        v.tag_configure("meta", foreground=C.MUTED, font=SMALL)
        v.tag_configure("li", lmargin1=px(10), lmargin2=px(26))
        v.tag_configure("done", foreground=C.MUTED, overstrike=True)
        v.tag_configure("hit", background=C.HIT)
        self._ch = font.Font(root=w, family=FAMILY, size=11).measure("n" * MEASURE)
        v.bind("<Configure>", lambda e: v.tag_configure("measure", rmargin=max(0, e.width - px(48) - self._ch)))
        v.tag_raise("sel")
        panes.add(right, minsize=px(360))
        title_bar(w)

    # --------------------------------------------------------- ventana
    def show(self, path: str | None = None):
        if path:
            self.query.set("")
        self.refresh(select=path)
        self.win.deiconify()
        self.win.lift()
        self.win.focus_force()
        self.tree.focus_set()  # las flechas recorren las notas desde el principio

    def restore(self, old: MainWindow):
        """Continúa donde estaba la ventana anterior (al cambiar de tema)."""
        self.win.geometry(old.win.geometry())
        self.query.set(old.query.get())
        if old.visible:
            self.refresh(select=str(old.note.path) if old.note else None)
            self.win.deiconify()

    def destroy(self):
        if self._search_job:
            self.win.after_cancel(self._search_job)
        self.win.destroy()

    def hide(self):
        self.win.withdraw()
        self.app.window_closed()

    @property
    def visible(self) -> bool:
        return self.win.state() != "withdrawn"

    def refresh(self, select: str | None = None):
        """Relee la carpeta de notas y conserva la selección."""
        self.items = library.scan(Path(self.app.cfg["notes_dir"]))
        self._fill(select or (str(self.note.path) if self.note else None))
        self.refresh_state()

    def refresh_state(self):
        app = self.app
        rec = app.rec is not None
        self.btn_rec.configure(text="■  Terminar" if rec else "●  Grabar")
        self.btn_try.configure(state="disabled" if rec or app.processing else "normal")
        self._refresh_strip()
        self._types = templates.load_all()
        names = [t["name"] for t in self._types.values()]
        if list(self.type["values"]) != names:
            self.type["values"] = names
        self.type.set(self._types.get(app.template, self._types[templates.DEFAULT])["name"])
        can_redo = bool(self.note and self._segments) and (app.cfg["llm"].get("mode") != "none" or app.cfg["cloud"]["provider"]) and not app.redoing
        self.btn_redo.configure(state="normal" if can_redo else "disabled")

    # ----------------------------------------------------------- lista
    def _typed(self, *_):
        if self._search_job:
            self.win.after_cancel(self._search_job)
        self._search_job = self.win.after(180, self._fill)

    def _fill(self, select: str | None = None):
        self._search_job = None
        select = select or (str(self.note.path) if self.note else None)
        found = library.search(self.items, self.query.get())
        self.tree.delete(*self.tree.get_children())
        self.shown = {str(n.path): n for n in found}
        for key, n in self.shown.items():
            self.tree.insert("", "end", iid=key)
        self._label_rows()
        self.empty_clear.pack_forget()
        if found:
            self.empty.place_forget()
            key = select if select in self.shown else str(found[0].path)
            self.tree.selection_set(key)
            self.tree.see(key)
            self._selected()  # ya; el evento de la lista llega más tarde y no encuentra nada que cambiar
        else:
            self.empty_text.configure(text="Ninguna nota contiene esas palabras.\nPrueba con menos palabras." if self.items else
                                 "Aquí aparecerán tus notas.")
            if self.items:
                self.empty_clear.pack(pady=(px(12), 0))
            self.empty.place(relx=0.5, rely=0.35, anchor="center")
            self._display(None)

    def _label_rows(self):
        width = max(self.tree.winfo_width(), px(200)) - px(32)
        for key, n in self.shown.items():
            title = fit(n.title, width, self._list_font.measure)
            self.tree.item(key, text=f" {title}\n {subtitle(n)}")

    def _selected(self, _e=None):
        sel = self.tree.selection()
        if sel:
            self._display(self.shown.get(sel[0]))

    # ---------------------------------------------------------- lectura
    def _display(self, note: library.Note | None):
        state = (str(note.path), note.text, self.query.get()) if note else None
        if note and state == self._drawn:
            self.note = note
            return
        self._drawn = state
        same = bool(note and self.note and note.path == self.note.path)
        top = self.view.yview()[0]
        self.note = note
        self._segments = library.segments(note.text) if note else []
        for f, on, opts in ((self.tools, note, {"fill": "x", "padx": px(20), "pady": (px(10), 0)}),
                            (self.reader, note, {"fill": "both", "expand": True, "pady": (px(8), 0)}),
                            (self.welcome, not self.items, {"fill": "x", "padx": px(36), "pady": px(36)})):
            if on and not f.winfo_manager():
                f.pack(**opts)
            elif not on:
                f.pack_forget()
        v = self.view
        v.configure(state="normal")
        v.delete("1.0", "end")
        for t in v.tag_names():
            if t.startswith("task-"):
                v.tag_delete(t)
        if note:
            self._render(note)
            v.tag_add("measure", "1.0", "end")
            self._highlight()
            if same:
                v.yview_moveto(top)
        v.configure(state="disabled")
        self.refresh_state()

    def _render(self, note: library.Note):
        v = self.view
        self._boxes: dict[int, ttk.Checkbutton] = {}
        lines = library.lines(library.body(note.text))
        raw = note.text.split("\n")
        md = note.path.suffix == ".md"
        info = []  # Fecha, duración… en una sola línea bajo el título
        in_props = True
        for i, ln in enumerate(lines):
            following = lines[i + 1] if i + 1 < len(lines) else ""
            if not md and re.fullmatch(r"=+|-+", ln):
                continue
            if i == 0:
                v.insert("end", ln.lstrip("# ") + "\n", "h1")
            elif ln.startswith("### "):
                v.insert("end", ln[4:] + "\n", "h3")
            elif ln.startswith("## "):
                in_props = False
                v.insert("end", ln[3:] + "\n", "h2")
            elif not md and following and set(following) == {"-"}:
                v.insert("end", ln.capitalize() + "\n", "h2")
            elif m := re.match(r"(?:- )?\[( |x|X)\] (.*)", ln):
                self._task(i, raw[i].rstrip("\r"), m[1] != " ", m[2])
            elif in_props and re.match(r"- \*\*[^*]+:\*\* ", ln):
                info.append(ln.split(":** ", 1)[1])
                if not re.match(r"- \*\*[^*]+:\*\* ", following):
                    v.insert("end", "  ·  ".join(info) + "\n", "meta")
            elif ln.startswith("- "):
                self._inline("•  " + ln[2:], "li")
            elif ln.strip():
                self._inline(ln)
        if self._segments:
            v.insert("end", "Transcripción\n", "h2")
            for s in self._segments:
                v.insert("end", f"{notes.fmt_ts(s['start'])}  ", "meta")
                v.insert("end", f"{s['who']}: ", "b")
                v.insert("end", s["text"] + "\n")

    def _inline(self, text: str, *tags):
        """Inserta una línea respetando las **negritas**."""
        pos = 0
        for m in _BOLD.finditer(text):
            self.view.insert("end", text[pos:m.start()], tags)
            self.view.insert("end", m[1], (*tags, "b"))
            pos = m.end()
        self.view.insert("end", text[pos:] + "\n", tags)

    def _task(self, index: int, raw: str, done: bool, text: str):
        v, tag = self.view, f"task-{index}"
        # Casilla real: también se llega con Tab y se marca con Espacio.
        var = tk.BooleanVar(v, value=done)
        box = self._boxes[index] = ttk.Checkbutton(v, variable=var, cursor="hand2",
                                                   command=lambda: self._toggle(index, raw, keyboard=True))
        box.var = var
        start = v.index("end-1c")
        v.window_create("end", window=box, padx=px(2))
        v.tag_add("li", start)
        self._inline(text, "li", tag, *(["done"] if done else []))
        v.tag_bind(tag, "<Button-1>", lambda e: self._toggle(index, raw))
        v.tag_bind(tag, "<Enter>", lambda e: v.configure(cursor="hand2"))
        v.tag_bind(tag, "<Leave>", lambda e: v.configure(cursor="arrow"))

    def _toggle(self, index: int, raw: str, keyboard: bool = False):
        try:
            if not library.toggle_task(self.note.path, index, raw):
                self.app.warn("La nota había cambiado; reintenta")
        except (OSError, UnicodeDecodeError) as e:
            messagebox.showerror("Escriba", f"No se pudo guardar el cambio:\n{e}", parent=self.win)
        # Fuera del evento: al recargar se borran las etiquetas que lo están despachando.
        def reload():
            self.refresh()
            if keyboard and index in self._boxes:
                self.view.see(self._boxes[index])
                self.win.update_idletasks()  # Tk no da el foco a un control que aún no se ha dibujado
                self._boxes[index].focus_set()

        self.win.after_idle(reload)

    def _highlight(self):
        first = None
        for word in self.query.get().split():
            pos = "1.0"
            count = tk.IntVar()
            while pos := self.view.search(word, pos, "end", nocase=True, count=count):
                if not count.get():
                    break
                end = f"{pos}+{count.get()}c"
                self.view.tag_add("hit", pos, end)
                first = first if first and self.view.compare(first, "<=", pos) else pos
                pos = end
        if first:
            self.view.see(first)

    def _build_welcome(self, parent: tk.Frame):
        """Primera vez: qué va a pasar y una prueba corta para comprobar el micrófono."""
        f = self.welcome = tk.Frame(parent, bg=C.BG)
        seconds = self.app.cfg["min_meeting_seconds"]
        for text, fnt, color, gap in (
                ("Haz una prueba antes de tu próxima reunión", (FAMILY, 16, "bold"), C.FG, px(10)),
                (f"Pulsa «Grabar una prueba», habla más de {seconds} segundos y pulsa «Terminar». "
                 "Escriba escribirá la nota y la verás aquí.", (FAMILY, 11), C.FG, px(18))):
            tk.Label(f, text=text, bg=C.BG, fg=color, font=fnt, anchor="w", justify="left", wraplength=px(480)).pack(
                fill="x", pady=(0, gap))
        self.btn_try = button(f, "Grabar una prueba", self._record, "primary")
        self.btn_try.pack(anchor="w")
        tk.Label(f, text="El audio se procesa en este equipo y se borra al crear la nota, salvo que en Ajustes elijas "
                 "conservarlo. En una reunión real, avisa a los demás de que vas a grabar.", bg=C.BG, fg=C.MUTED, font=FONT,
                 anchor="w", justify="left", wraplength=px(480)).pack(fill="x", pady=(px(24), 0))

    # ------------------------------------------- franja de estado
    def _build_strip(self, top: tk.Frame):
        """Lo que está pasando ahora: grabación, procesamiento o un fallo con su salida."""
        self._strip_after = top
        s = self.strip = tk.Frame(self.win, bg=C.PANEL, padx=px(14), pady=px(8))
        self.status = tk.Label(s, bg=C.PANEL, fg=C.MUTED, font=BOLD, anchor="w")
        self.status.pack(side="left")
        self.live = tk.Frame(s, bg=C.PANEL)
        self.levels = {}
        for name, text in (("me", "Tú"), ("others", "Otros")):
            tk.Label(self.live, text=text, bg=C.PANEL, fg=C.MUTED, font=SMALL).pack(side="left", padx=(px(14), px(5)))
            self.levels[name] = ttk.Progressbar(self.live, length=px(56), maximum=1, style=f"{name}.Horizontal.TProgressbar")
            self.levels[name].pack(side="left")
        button(self.live, "Descartar…", self.app.discard).pack(side="right", padx=(px(20), 0))
        button(self.live, "Apuntes", self.app.toggle_notes).pack(side="right", padx=px(8))
        self.btn_pause = button(self.live, "Pausar", self._pause)
        self.btn_pause.pack(side="right")
        self.work = ttk.Progressbar(s, length=px(200), maximum=100, style="work.Horizontal.TProgressbar")
        self.btn_retry = button(s, "Reintentar", self.app.retry, "primary")
        self.btn_drop = button(s, "Borrar audio…", self.app.discard_failed)

    def _refresh_strip(self):
        text, kind = self.app.status()
        self.hint.configure(text=text if not kind else "")
        if not kind:
            self.strip.pack_forget()
            return
        if not self.strip.winfo_manager():
            self.strip.pack(fill="x", before=self.panes)
        self.status.configure(text=text, fg={"rec": C.RED, "error": C.RED, "busy": C.AMBER}[kind])
        pct = self.app.progress_pct if kind == "busy" else None
        for widget, on, opts in ((self.live, kind == "rec", {"side": "left", "fill": "x", "expand": True}),
                                 (self.work, pct is not None, {"side": "left", "padx": px(14)}),
                                 (self.btn_retry, kind == "error", {"side": "right"}),
                                 (self.btn_drop, kind == "error", {"side": "right", "padx": px(8)})):
            if on and not widget.winfo_manager():
                widget.pack(**opts)
            elif not on:
                widget.pack_forget()
        if pct is not None:
            self.work["value"] = pct
        if kind == "rec":
            self.btn_pause.configure(text="Reanudar" if self.app.rec.paused else "Pausar")

    def set_levels(self, **levels: float):
        for name, value in levels.items():
            self.levels[name]["value"] = value

    def _pause(self):
        self.app.toggle_pause()
        self.refresh_state()

    def _clear_search(self):
        self.query.set("")
        self.search.focus_set()

    # --------------------------------------------------------- acciones
    def _record(self):
        self.app.manual_stop() if self.app.rec is not None else self.app.manual_start()
        self.refresh_state()

    def _type_changed(self, _e):
        self.app.set_template(list(self._types)[self.type.current()])
        self.type.selection_clear()

    def edit_types(self):
        types_dialog.TypesDialog(self.app, self.win, confirm)

    def _open(self):
        if self.note:
            self.app.open_file(str(self.note.path))

    def _edit(self):
        if self.note:
            self.app.edit_note(self.note)

    def _copy(self):
        self.win.clipboard_clear()
        self.win.clipboard_append(library.body(self.note.text))
        self.btn_copy.configure(text="Copiado ✓")
        self.win.after(1500, lambda: self.btn_copy.configure(text="Copiar"))

    def _redo_menu(self):
        menu = tk.Menu(self.win, tearoff=0)
        path = str(self.note.path)
        for key, t in templates.load_all().items():
            menu.add_command(label=f"Como «{t['name']}»", command=lambda k=key: self.app.redo(path, k))
        menu.add_separator()
        menu.add_command(label="Editar los tipos…", command=self.edit_types)
        b = self.btn_redo
        try:
            menu.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height())
        finally:
            menu.grab_release()


class Settings:
    """Los ajustes de uso diario; el resto sigue en config.json."""

    def __init__(self, app, parent: tk.Misc):
        self.app = app
        cfg = app.cfg
        w = self.win = tk.Toplevel(parent, bg=C.BG, padx=px(20), pady=px(16))
        w.withdraw()
        w.title("Ajustes de Escriba")
        w.resizable(False, False)
        w.bind("<Escape>", lambda e: self._cancel())
        w.protocol("WM_DELETE_WINDOW", self._cancel)
        w.columnconfigure(1, weight=1)
        self.name = tk.StringVar(value=cfg.get("user_name", ""))
        self.themes = {p["name"]: key for key, p in theme.PALETTES.items()}
        self.theme = tk.StringVar(value=C.name)
        self.folder = tk.StringVar(value=cfg["notes_dir"])
        current = cfg["whisper"].get("language")
        self.langs = dict(LANGUAGES)
        if current not in self.langs.values():
            self.langs[current] = current
        self.lang = tk.StringVar(value=next(k for k, v in self.langs.items() if v == current))
        self.auto = tk.BooleanVar(value=app.auto)
        self.browsers = tk.BooleanVar(value=bool(cfg.get("detect_browsers")))
        self.audio = tk.BooleanVar(value=bool(cfg.get("keep_audio")))
        self.had_login = autostart.entry_path().exists()
        self.login = tk.BooleanVar(value=self.had_login)

        self._label(0, "Tu nombre", "Sustituye a «Yo» en las notas")
        first = ttk.Entry(w, textvariable=self.name, font=FONT, width=38)
        first.grid(row=0, column=1, sticky="ew", pady=px(6))
        self._label(1, "Carpeta de notas", "Las notas anteriores no se mueven")
        row = tk.Frame(w, bg=C.BG)
        row.grid(row=1, column=1, sticky="ew")
        self.folder_box = ttk.Entry(row, textvariable=self.folder, font=FONT)
        self.folder_box.pack(side="left", fill="x", expand=True)
        button(row, "Elegir…", self._browse).pack(side="left", padx=(px(6), 0))
        self.cloud = tk.Label(w, bg=C.BG, fg=C.AMBER, font=SMALL, anchor="w", justify="left", wraplength=px(340))
        self.cloud.grid(row=2, column=1, sticky="ew")
        self.folder.trace_add("write", self._check_cloud)
        self._label(3, "Idioma de las reuniones", "Fijarlo evita errores si siempre es el mismo")
        ttk.Combobox(w, textvariable=self.lang, values=list(self.langs), state="readonly", font=FONT).grid(
            row=3, column=1, sticky="ew", pady=px(6))
        self._label(4, "Tema", "Colores de Escriba")
        ttk.Combobox(w, textvariable=self.theme, values=list(self.themes), state="readonly", font=FONT).grid(
            row=4, column=1, sticky="ew", pady=px(6))
        self._label(5, "Modelo de resumen", "En tu equipo o por internet")
        self.models: model_dialog.ModelDialog | None = None
        row = tk.Frame(w, bg=C.BG)
        row.grid(row=5, column=1, sticky="ew", pady=px(6))
        button(row, "Cambiar…", self._change_model).pack(side="right", padx=(px(6), 0))
        self.model = tk.Label(row, bg=C.BG, fg=C.FG, font=FONT, anchor="w", justify="left", wraplength=px(250))
        self.model.pack(side="left", fill="x", expand=True)
        self._show_model()
        for i, (var, text) in enumerate((
                (self.auto, "Grabar solo al detectar una reunión (Teams, Zoom…)"),
                (self.browsers, "Detectar también las reuniones en el navegador (Meet)"),
                (self.login, "Abrir Escriba al iniciar sesión"),
                (self.audio, "Conservar el audio después de crear la nota")), 6):
            box = ttk.Checkbutton(w, text=text, variable=var)
            box.grid(row=i, column=0, columnspan=2, sticky="w", pady=px(4), padx=(px(26) if var is self.browsers else 0, 0))
            if var is self.browsers:
                self.browsers_box = box
        self.auto.trace_add("write", self._check_auto)
        self._check_auto()
        foot = tk.Frame(w, bg=C.BG)
        foot.grid(row=10, column=0, columnspan=2, sticky="e", pady=(px(14), 0))
        button(foot, "Cancelar", self._cancel).pack(side="left", padx=px(8))
        button(foot, "Guardar", self._save, "primary").pack(side="left")
        self._initial = self._values()
        self._check_cloud()
        title_bar(w)
        w.update_idletasks()
        w.deiconify()
        w.lift()
        w.focus_force()
        first.focus_set()

    def _label(self, row: int, title: str, hint: str):
        f = tk.Frame(self.win, bg=C.BG)
        f.grid(row=row, column=0, sticky="w", padx=(0, px(18)), pady=px(6))
        tk.Label(f, text=title, bg=C.BG, fg=C.FG, font=BOLD, anchor="w").pack(fill="x")
        tk.Label(f, text=hint, bg=C.BG, fg=C.MUTED, font=SMALL, anchor="w").pack(fill="x")

    def _show_model(self):
        self.model.configure(text=model_dialog.describe(self.app.cfg))

    def _change_model(self):
        """Se guarda por su cuenta, porque antes hay que probar que el modelo funciona."""
        self.models = model_dialog.ModelDialog(self.app, self.win, self._show_model)

    def _values(self) -> tuple:
        return tuple(v.get() for v in (self.name, self.folder, self.lang, self.theme, self.auto, self.browsers, self.audio, self.login))

    def _cancel(self):
        if self._values() == self._initial or confirm(
                self.win, "Hay cambios sin guardar", "Si cierras ahora, los ajustes se quedan como estaban.",
                "Cerrar sin guardar", "Seguir editando"):
            self.win.destroy()

    def _check_auto(self, *_):
        """El navegador solo cuenta si la detección está activada."""
        self.browsers_box.state(["!disabled" if self.auto.get() else "disabled"])

    def _browse(self):
        d = filedialog.askdirectory(parent=self.win, initialdir=self.folder.get(), title="Carpeta para las notas")
        if d:
            self.folder.set(str(Path(d)))

    def _check_cloud(self, *_):
        self._folder_message("⚠ Esta carpeta se sincroniza con la nube: las notas saldrán de tu equipo."
                             if config.is_cloud_path(self.folder.get()) else "", C.AMBER)

    def _folder_message(self, text: str, color: str):
        self.cloud.configure(text=text, fg=color)
        self.cloud.grid() if text else self.cloud.grid_remove()  # sin mensaje no deja un hueco

    def _save(self):
        folder = Path(self.folder.get().strip()).expanduser()
        try:
            if not folder.is_absolute():
                raise OSError("Escribe la ruta completa de la carpeta.")
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as e:  # el error, junto al campo que hay que corregir
            reason = e.strerror or str(e)
            self._folder_message(f"✕ No se puede usar esta carpeta: {reason}", C.RED)
            self.folder_box.focus_set()
            return
        try:
            if self.login.get() != self.had_login:
                autostart.enable() if self.login.get() else autostart.disable()
                self.had_login = self.login.get()
            self.app.save_settings({"theme": self.themes[self.theme.get()], "user_name": self.name.get().strip(), "notes_dir": str(folder),
                                    "detect_browsers": self.browsers.get(), "keep_audio": self.audio.get(),
                                    "whisper": {"language": self.langs[self.lang.get()]}})
        except Exception as e:  # noqa: BLE001
            log.exception("No se pudieron guardar los ajustes")
            messagebox.showerror("Escriba", f"No se pudieron guardar los ajustes:\n{e}", parent=self.win)
            return
        if self.auto.get() != self.app.auto:
            self.app.set_auto(self.auto.get())
        self.win.destroy()

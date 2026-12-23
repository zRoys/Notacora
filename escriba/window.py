"""Ventana principal: grabar, buscar y leer notas, y ajustes."""
from __future__ import annotations

import datetime as dt
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, font, messagebox, ttk

from . import autostart, blocks, config, library, model_dialog, notes, templates, theme, types_dialog
from .config import get_logger
from .note_editor import NoteEditor
from .note_list import NoteList, fit  # noqa: F401
from .theme import C, BOLD, FAMILY, FONT, SMALL, button, icon, logo, px, title_bar

log = get_logger("window")
MEASURE = 72  # caracteres por línea como máximo: más ancho cansa al leer

MONTHS = "ene feb mar abr may jun jul ago sep oct nov dic".split()
MONTH_NAMES = "Enero Febrero Marzo Abril Mayo Junio Julio Agosto Septiembre Octubre Noviembre Diciembre".split()
LANGUAGES = {"Detectar automáticamente": None, "Español": "es", "Inglés": "en", "Portugués": "pt",
             "Francés": "fr", "Alemán": "de", "Italiano": "it"}
TABS = {"summary": "Resumen", "actions": "Tareas", "decisions": "Decisiones", "transcript": "Transcripción"}
NOTHING = {"summary": "Escribe aquí…", "actions": "No hay tareas en esta reunión. Escribe para añadir una.",
           "decisions": "No se anotaron decisiones. Escribe para añadir una.", "transcript": "Esta nota no tiene transcripción."}
SAVE_AFTER = 800  # ms sin escribir
FILTERS = {"all": "Todas las reuniones", "open": "Con tareas pendientes", "week": "Últimos 7 días", "month": "Últimos 30 días"}
DAYS_APART = 14  # las reuniones recientes se agrupan por día; las anteriores, por mes


def day(date: dt.date) -> str:
    return f"{date.day} {MONTHS[date.month - 1]} {date.year}"


def group(date: dt.date, today: dt.date) -> str:
    days = (today - date).days
    if days in (0, 1):
        return ("Hoy", "Ayer")[days]
    return day(date) if days < DAYS_APART else f"{MONTH_NAMES[date.month - 1]} {date.year}"


def subtitle(n: library.Note, today: dt.date) -> str:
    by_day = (today - n.start.date()).days < DAYS_APART
    parts = [f"{n.start:%H:%M}" if by_day else f"{n.start.day} {MONTHS[n.start.month - 1]}, {n.start:%H:%M}"]
    if n.duration:
        parts.append(n.duration)
    if n.open_tasks:
        parts.append(f"{n.open_tasks} pendiente{'s' if n.open_tasks > 1 else ''}")
    return " · ".join(parts)


def put(widget: tk.Widget, **options):
    """`configure` solo si algo cambió: repetirlo obliga a Tk a recolocar y redibujar."""
    if getattr(widget, "last_put", None) != options:
        widget.last_put = options
        widget.configure(**options)


def auto_hide(bar: ttk.Scrollbar, content: tk.Widget, first: str, last: str):
    """Mueve la barra; sin nada que desplazar la quita, porque solo estorba."""
    bar.set(first, last)
    if float(first) <= 0 and float(last) >= 1:
        bar.pack_forget()
    elif not bar.winfo_manager() and content.winfo_manager():
        bar.pack(side="right", fill="y", before=content)


def confirm(parent: tk.Misc, title: str, message: str, action: str, keep: str) -> bool:
    """Pregunta con botones que dicen lo que hacen, en vez de Sí/No. Esc o cerrar = `keep`."""
    w = tk.Toplevel(parent, bg=C.BG, padx=px(22), pady=px(18))
    w.withdraw()
    w.title("Notacora")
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
        self.tab, self.filter = "summary", "all"
        self._looked: tuple | None = None  # nota y búsqueda para las que ya se eligió pestaña
        self._drawn: tuple | None = None  # lo que muestra ahora el lector
        self._dirty, self._save_job, self._typed_at = False, None, 0.0
        self._base: list[blocks.Shown] = []  # los bloques tal como están en el archivo
        w = self.win = tk.Toplevel(app.root, bg=C.BG)
        w.withdraw()
        w.title("Notacora")
        w.geometry(f"{px(1040)}x{px(680)}")
        w.minsize(px(900), px(420))
        w.protocol("WM_DELETE_WINDOW", self.hide)
        w.bind("<Control-f>", lambda e: self.search.focus_set())
        w.bind("<Control-e>", lambda e: self._edit())
        w.bind("<F5>", lambda e: self.refresh())

        top = tk.Frame(w, bg=C.HEAD, padx=px(14), pady=px(10))
        top.pack(fill="x")
        logo(top).pack(side="left")
        tk.Label(top, text="Notacora", bg=C.HEAD, fg=C.HEAD_FG, font=(FAMILY, 14, "bold")).pack(side="left", padx=(px(8), 0))
        tk.Frame(top, bg=C.HEAD_LINE, width=1).pack(side="left", fill="y", padx=px(16))
        self.btn_rec = button(top, "●  Grabar", self._record, "record", width=11)
        self.btn_rec.pack(side="left")
        self.type = ttk.Combobox(top, state="readonly", width=18, height=20, font=FONT)
        self.type.pack(side="left", padx=(px(14), px(6)))
        self.type.bind("<<ComboboxSelected>>", self._type_changed)
        button(top, "Tipos de reunión", self.edit_types, "flat", "types").pack(side="left")
        gear = icon("settings", C.FG)
        button(top, "" if gear else "Ajustes", app.open_settings, "flat", "settings").pack(side="right")
        state = tk.Frame(top, bg=C.HEAD)
        state.pack(side="right", padx=px(10))
        self.hint = tk.Label(state, bg=C.HEAD, fg=C.HEAD_MUTED, font=SMALL)
        self.hint.pack(side="right")
        self.dot = tk.Canvas(state, width=px(8), height=px(8), bg=C.HEAD, highlightthickness=0)
        self.dot.create_oval(0, 0, px(8) - 1, px(8) - 1, outline="", tags="dot")
        self._dot_color = ""
        self.dot.pack(side="right", padx=px(7))
        tk.Frame(w, bg=C.LINE, height=1).pack(fill="x")
        self._build_strip(top)

        panes = self.panes = tk.PanedWindow(w, orient="horizontal", bg=C.LINE, bd=0, sashwidth=1)
        panes.pack(fill="both", expand=True)
        left = tk.Frame(panes, bg=C.PANEL)
        tk.Label(left, text="Reuniones", bg=C.PANEL, fg=C.FG, font=(FAMILY, 13, "bold"), anchor="w").pack(
            fill="x", padx=px(12), pady=(px(12), px(8)))
        row = tk.Frame(left, bg=C.PANEL)
        row.pack(fill="x", padx=px(12), pady=(0, px(4)))
        self.btn_filter = button(row, "" if icon("filter", C.FG) else "Filtrar", self._filter_menu, "", "filter")
        self.btn_filter.pack(side="right", fill="y", padx=(px(6), 0))
        self.query = tk.StringVar()
        lens = icon("search", C.MUTED)
        self.search = ttk.Entry(row, textvariable=self.query, font=FONT, width=1, style="Search.TEntry" if lens else "TEntry")
        self.search.pack(side="left", fill="x", expand=True)
        if lens:
            tk.Label(self.search, image=lens, bg=C.FIELD, bd=0).place(x=px(9), rely=0.5, anchor="w")
        self.placeholder = tk.Label(self.search, text="Buscar en tus notas", bg=C.FIELD, fg=C.MUTED, font=FONT, bd=0, cursor="xterm")
        self.placeholder.bind("<Button-1>", lambda e: self.search.focus_set())
        self._place_hint = lambda: self.placeholder.place(x=px(30 if lens else 9), rely=0.5, anchor="w")
        self._place_hint()
        self.search.bind("<Escape>", lambda e: self._clear_search())
        self.search.bind("<Down>", lambda e: self.list.focus_set())
        self.query.trace_add("write", self._typed)
        button(left, "Abrir carpeta de notas", app.open_folder, "flat", "folder", anchor="w").pack(
            side="bottom", fill="x", padx=px(4), pady=px(4))
        tk.Frame(left, bg=C.LINE, height=1).pack(side="bottom", fill="x", padx=px(12))
        box = tk.Frame(left, bg=C.PANEL)
        box.pack(fill="both", expand=True)
        bar = ttk.Scrollbar(box)
        self.list = NoteList(box, self._selected, self._open, lambda a, b: auto_hide(bar, self.list, a, b))
        bar.configure(command=self.list.yview)
        self.list.pack(fill="both", expand=True)
        self.empty = tk.Frame(box, bg=C.PANEL)
        self.empty_text = tk.Label(self.empty, bg=C.PANEL, fg=C.MUTED, font=FONT, justify="center", wraplength=px(230))
        self.empty_text.pack()
        self.empty_clear = button(self.empty, "Ver todas", self._clear_search)
        panes.add(left, width=px(310), minsize=px(220))

        right = tk.Frame(panes, bg=C.BG)
        head = self.head = tk.Frame(right, bg=C.BG)
        self.tools = tk.Frame(head, bg=C.BG)
        self.tools.pack(fill="x", pady=(0, px(12)))
        # Ancho fijo: «Copiado ✓» no mueve el resto. Con icono, Tk lo mide en píxeles.
        self.btn_copy = button(self.tools, "Copiar", self._copy, "small", "copy", width=px(76) if icon("copy", C.FG) else 10)
        self.btn_open = button(self.tools, "Abrir archivo", self._open, "small", "file")
        self.btn_redo = button(self.tools, "Rehacer resumen…", self._redo_menu, "small", "redo")
        for b in (self.btn_redo, self.btn_open, self.btn_copy):
            b.pack(side="right", padx=(px(6), 0))
        for b in (self.btn_copy, self.btn_open, self.btn_redo):
            b.lift()  # Tab los recorre de izquierda a derecha
        self.saved = tk.Label(self.tools, bg=C.BG, fg=C.MUTED, font=SMALL, anchor="w", justify="left", wraplength=px(300))
        self.saved.pack(side="left")
        self._build_title(head)
        self.info = tk.Frame(head, bg=C.BG)
        self.info.pack(fill="x", pady=(px(4), px(12)))
        self.facts = {}
        self._facts_shown: list[str] = []
        for key in ("date", "time", "duration", "app", "people"):
            self.facts[key] = tk.Label(self.info, bg=C.BG, fg=C.MUTED, font=SMALL, image=icon(key, C.MUTED), compound="left",
                                       anchor="w", justify="left")
        self.facts["people"].bind("<Configure>", lambda e: e.widget.configure(wraplength=max(px(60), e.width - px(24))))
        self._build_tabs(head)
        self._build_welcome(right)
        body = self.reader = tk.Frame(right, bg=C.BG)
        self.view = v = tk.Text(body, bg=C.BG, fg=C.FG, relief="flat", wrap="word", font=(FAMILY, 11), padx=px(22),
                                pady=px(8), spacing1=px(3), spacing2=px(6), spacing3=px(4), state="disabled", insertbackground=C.FG, insertwidth=px(2),
                                highlightthickness=px(2), highlightbackground=C.BG, highlightcolor=C.ACCENT, width=1, height=1,
                                selectbackground=C.SELECTED, selectforeground=C.FG)
        v.bind("<FocusOut>", lambda e: self.flush(), add="+")
        bar2 = ttk.Scrollbar(body, command=v.yview)
        v.configure(yscrollcommand=lambda a, b: auto_hide(bar2, v, a, b))
        v.pack(fill="both", expand=True)
        self.editor = NoteEditor(v, self._changed)
        v.tag_configure("hit", background=C.HIT)
        self._ch = font.Font(root=w, family=FAMILY, size=11).measure("n" * MEASURE)
        v.bind("<Configure>", lambda e: v.tag_configure("measure", rmargin=max(0, e.width - px(48) - self._ch)))
        v.tag_raise("sel")
        panes.add(right, minsize=px(360))
        title_bar(w)

    def _build_title(self, head: tk.Frame):
        t = self.title = tk.Text(head, bg=C.BG, fg=C.FG, font=(FAMILY, 18, "bold"), height=1, width=1, wrap="word", bd=0, undo=True,
                                 highlightthickness=0, insertbackground=C.FG, insertwidth=px(2), selectbackground=C.SELECTED,
                                 selectforeground=C.FG)
        t.pack(fill="x")

        def fit_height(_e=None):
            lines = t.count("1.0", "end", "update", "displaylines")
            put(t, height=max(1, min(4, (lines[0] if isinstance(lines, tuple) else lines) or 1)))

        def modified(_e):
            if t.edit_modified():
                t.edit_modified(False)
                fit_height()
                if self.note and self._title() != self.note.title:
                    self._changed()

        def paste(_e):
            try:
                text = " ".join(t.clipboard_get().split())
            except tk.TclError:
                return "break"
            if t.tag_ranges("sel"):
                t.delete("sel.first", "sel.last")
            t.insert("insert", text)
            return "break"

        def to_body(_e):
            self.view.focus_set()
            return "break"

        t.bind("<Configure>", fit_height)
        t.bind("<<Modified>>", modified)
        t.bind("<<Paste>>", paste)
        t.bind("<FocusOut>", lambda e: self.flush())
        for key in ("<Return>", "<KP_Enter>", "<Tab>", "<Control-o>"):
            t.bind(key, to_body)
        t.bind("<Shift-Tab>", lambda e: (t.tk_focusPrev().focus_set(), "break")[1])

    def _title(self) -> str:
        return " ".join(self.title.get("1.0", "end").split())

    def _set_title(self, text: str):
        if self._title() != text:
            self.title.delete("1.0", "end")
            self.title.insert("1.0", text)
            self.title.edit_reset()

    def _build_tabs(self, parent: tk.Frame):
        row = tk.Frame(parent, bg=C.BG)
        row.pack(fill="x")
        tk.Frame(parent, bg=C.LINE, height=1).pack(fill="x")
        self.tabs = {}
        for key, text in TABS.items():
            cell = tk.Frame(row, bg=C.BG)
            cell.pack(side="left", padx=(0, px(4)))
            b = button(cell, text, lambda k=key: self._show_tab(k), "flat", key)
            b.configure(padx=px(8))
            b.pack()
            mark = tk.Frame(cell, bg=C.BG, height=px(3))
            mark.pack(fill="x")
            self.tabs[key] = (b, mark)

    def _show_tab(self, key: str):
        if key != self.tab and self.leave():
            self.tab = key
            self._drawn = None
            note, self.note = self.note, None  # otra pestaña empieza por arriba
            self._display(note)

    def _paint_tabs(self, note: library.Note):
        for key, (b, mark) in self.tabs.items():
            on = key == self.tab
            count = f" ({note.open_tasks})" if key == "actions" and note.open_tasks else ""
            image = icon(key, C.ACCENT if on else C.MUTED)
            put(b, text=TABS[key] + count, image=image, fg=C.FG if on else C.MUTED)
            put(mark, bg=C.ACCENT if on else C.BG)

    # --------------------------------------------------------- ventana
    def show(self, path: str | None = None):
        if path:
            self.query.set("")
            self._set_filter("all")
        self.refresh(select=path)
        self.win.deiconify()
        self.win.lift()
        self.win.focus_force()
        self.list.focus_set()  # las flechas recorren las notas desde el principio

    def restore(self, old: MainWindow):
        """Continúa donde estaba la ventana anterior (al cambiar de tema)."""
        self.win.geometry(old.win.geometry())
        self.query.set(old.query.get())
        self.tab = old.tab
        self._set_filter(old.filter)
        if old.visible:
            self.refresh(select=str(old.note.path) if old.note else None)
            self.win.deiconify()

    def destroy(self):
        if self._save_job:
            self.win.after_cancel(self._save_job)
        if self._search_job:
            self.win.after_cancel(self._search_job)
        self.win.destroy()

    def hide(self):
        if not self.leave():
            return
        self.win.withdraw()
        self.app.window_closed()

    @property
    def visible(self) -> bool:
        return self.win.state() != "withdrawn"

    @property
    def typing(self) -> bool:
        return time.monotonic() - self._typed_at < 10

    def refresh(self, select: str | None = None):
        """Relee la carpeta de notas y conserva la selección."""
        self.items = library.scan(Path(self.app.cfg["notes_dir"]))
        self._fill(select or (str(self.note.path) if self.note else None))
        self.refresh_state()

    def refresh_state(self):
        app = self.app
        rec = app.rec is not None
        put(self.btn_rec, text="■  Terminar" if rec else "●  Grabar")
        put(self.btn_try, state="disabled" if rec or app.processing else "normal")
        self._refresh_strip()
        self._types = templates.load_all()
        names = [t["name"] for t in self._types.values()]
        if list(self.type["values"]) != names:
            self.type["values"] = names
        self.type.set(self._types.get(app.template, self._types[templates.DEFAULT])["name"])
        can_redo = bool(self.note and self._segments) and (app.cfg["llm"].get("mode") != "none" or app.cfg["cloud"]["provider"]) and not app.redoing
        put(self.btn_redo, state="normal" if can_redo else "disabled")

    # ----------------------------------------------------------- lista
    def _typed(self, *_):
        if self.query.get():
            self.placeholder.place_forget()
        else:
            self._place_hint()
        if self._search_job:
            self.win.after_cancel(self._search_job)
        self._search_job = self.win.after(180, self._fill)

    def _set_filter(self, key: str):
        self.filter = key
        on = key != "all"
        self.btn_filter.configure(fg=C.ACCENT if on else C.FG, image=icon("filter", C.ACCENT if on else C.ICON))

    def _filter_menu(self):
        menu = tk.Menu(self.win, tearoff=0)
        self._filter_var = tk.StringVar(value=self.filter)
        for key, text in FILTERS.items():
            menu.add_radiobutton(label=text, value=key, variable=self._filter_var,
                                 command=lambda k=key: (self._set_filter(k), self._fill()))
        self._popup(menu, self.btn_filter)

    def _filtered(self, today: dt.date) -> list[library.Note]:
        if self.filter == "open":
            return [n for n in self.items if n.open_tasks]
        days = {"week": 7, "month": 30}.get(self.filter)
        return [n for n in self.items if (today - n.start.date()).days < days] if days else self.items

    def _fill(self, select: str | None = None):
        if self._search_job:
            self.win.after_cancel(self._search_job)
        self._search_job = None
        today = dt.date.today()
        select = select or (str(self.note.path) if self.note else None)
        found = library.search(self._filtered(today), self.query.get())
        self.shown = {str(n.path): n for n in found}
        self._fill_rows(today)
        self.empty_clear.pack_forget()
        if found:
            self.empty.place_forget()
            self.list.select(select if select in self.shown else str(found[0].path))
            self._selected()
        else:
            self.empty_text.configure(text="Ninguna reunión coincide con\nla búsqueda o el filtro." if self.items else
                                      "Aquí aparecerán tus notas.")
            if self.items:
                self.empty_clear.pack(pady=(px(12), 0))
            self.empty.place(relx=0.5, rely=0.35, anchor="center")
            self._display(None)

    def _fill_rows(self, today: dt.date):
        groups: dict[str, list] = {}
        for key, n in self.shown.items():
            groups.setdefault(group(n.start.date(), today), []).append((key, n.title, subtitle(n, today)))
        self.list.fill(list(groups.items()))

    def _selected(self):
        if self.list.selected:
            self._display(self.shown.get(self.list.selected))

    # ---------------------------------------------------------- lectura
    def _display(self, note: library.Note | None):
        if self._dirty and not (note and self.note and (note.path, note.text) == (self.note.path, self.note.text)):
            if not self.leave():
                if str(self.note.path) in self.shown:
                    self.list.select(str(self.note.path))
                return
            if note and self.note and note.path == self.note.path:
                note = self.note
        state = (str(note.path), note.text, self.query.get()) if note else None
        looked = (str(note.path), self.query.get()) if note else None
        if looked != self._looked:  # solo al llegar a la nota: después manda la pestaña que se pulse
            self._looked = looked
            if note and (words := library.fold(self.query.get()).split()):
                self._tab_with(words, note)
        if note and state == self._drawn:
            self.note = note
            return
        self._drawn = state
        same = bool(note and self.note and note.path == self.note.path)
        top = self.view.yview()[0]
        self.note = note
        self._segments = library.segments(note.text) if note else []
        for f, on, opts in ((self.head, note, {"fill": "x", "padx": px(24), "pady": (px(12), 0)}),
                            (self.reader, note, {"fill": "both", "expand": True}),
                            (self.welcome, not self.items, {"fill": "x", "padx": px(36), "pady": px(36)})):
            if on and not f.winfo_manager():
                f.pack(**opts)
            elif not on:
                f.pack_forget()
        if note:
            self._show_facts(note)
            self._paint_tabs(note)
            self._render(note)
            self._highlight()
            if same:
                self.view.yview_moveto(top)
        self.refresh_state()

    def _tab_with(self, words: list[str], note: library.Note):
        """Al buscar, abre la transcripción si las palabras solo están ahí."""
        inside = any(w in library.fold(library.body(note.text)) for w in words)
        if self.tab == "transcript" and inside:
            self.tab = "summary"
        elif not inside:
            self.tab = "transcript"

    def _show_facts(self, note: library.Note):
        self._set_title(note.title)
        facts = {"date": day(note.start.date()), "time": f"{note.start:%H:%M}", "duration": note.duration,
                 "app": library.prop(note.text, "app"), "people": library.prop(note.text, "people")}
        shown = [k for k, value in facts.items() if value]
        for key in shown:
            put(self.facts[key], text=f" {facts[key]}")
        if shown != self._facts_shown:
            self._facts_shown = shown
            for label in self.facts.values():
                label.pack_forget()
            for key in shown:
                self.facts[key].pack(side="left", padx=(0, px(14)), **({"fill": "x", "expand": True} if key == "people" else {}))

    def _render(self, note: library.Note):
        """Solo la pestaña a la vista; así una transcripción larga no retrasa abrir la nota."""
        put(self.saved, text="")
        if self.tab == "transcript":
            self._base = []
            said = [blocks.Block("say", f"{s['who']}: {s['text']}", ts=notes.fmt_ts(s["start"])) for s in self._segments]
            return self.editor.load(said, hint=NOTHING["transcript"], editable=bool(said))
        self._base = blocks.shown(library.lines(library.body(note.text)), note.path.suffix == ".md", self.tab)
        due = notes.HEADINGS.get(library.metadata(note).get("lang"), notes.HEADINGS["es"])["due"]
        self.editor.load([b for _, _, b in self._base], {"actions": "task", "decisions": "li"}.get(self.tab, "p"), due, NOTHING[self.tab])

    # ---------------------------------------------------------- guardado
    def _changed(self):
        self._dirty, self._typed_at = True, time.monotonic()
        put(self.saved, text="", fg=C.MUTED)
        if self._save_job:
            self.win.after_cancel(self._save_job)
        self._save_job = self.win.after(SAVE_AFTER, self.flush)

    def _edited(self) -> str:
        """La nota con lo que hay en pantalla. ValueError si no se podría volver a leer."""
        note, now = self.note, self.editor.blocks
        md = note.path.suffix == ".md"
        rows, said = library.lines(library.body(note.text)), None
        if self.tab == "transcript":
            said = "\n".join(f"[{b.ts}] {b.text}" for b in now if b.kind == "say" and b.text.partition(": ")[2].strip())
            said = said if said != library.transcript(note.text) else None
        else:
            lang = library.metadata(note).get("lang")
            rows = blocks.apply(rows, self._base, now, md, self.tab, lang if lang in notes.HEADINGS else "es")
        if self._title() != note.title:
            rows = blocks.with_title(rows, self._title())
        return library.edited(note.text, "\n".join(rows), said)

    def flush(self) -> bool:
        """Guarda lo escrito. False si no se pudo, con el motivo a la vista."""
        if self._save_job:
            self.win.after_cancel(self._save_job)
            self._save_job = None
        if not self._dirty:
            return True
        note = self.note
        try:
            text = self._edited()
            if text != note.text and not library.replace(note.path, text, expected=note.text):
                self._dirty = False  # la pregunta quita el foco y volvería a entrar aquí
                if not confirm(self.win, "La nota cambió mientras escribías", "Se modificó en otra ventana o programa. "
                               "Elige qué versión quieres conservar.", "Guardar la mía", "Usar la otra"):
                    self._drawn = None
                    self.win.after_idle(self.refresh)
                    return True
                self._dirty = True
                library.replace(note.path, text)
        except UnicodeDecodeError:
            return self._not_saved("el archivo no está en UTF-8")
        except ValueError as e:
            return self._not_saved(str(e))
        except OSError as e:
            log.exception("No se pudo guardar la nota")
            return self._not_saved(e.strerror or str(e))
        self._dirty = False
        put(self.saved, text="Guardado ✓", fg=C.MUTED)
        if text != note.text:
            self._saved(note, text)
        return True

    def _not_saved(self, reason: str) -> bool:
        put(self.saved, text=f"✕ Sin guardar: {reason}", fg=C.RED)
        return False

    def _saved(self, note: library.Note, text: str):
        """Pone al día la lista y los contadores sin tocar lo que se está escribiendo."""
        title = text.split("\n", 1)[0].lstrip("# ").strip()
        new = self.note = library.Note(note.path, title or note.title, note.start, text)
        self.items = [new if n.path == note.path else n for n in self.items]
        self._drawn = (str(new.path), text, self.query.get())
        self._segments = library.segments(text)
        if self.tab != "transcript":
            self._base = blocks.shown(library.lines(library.body(text)), new.path.suffix == ".md", self.tab)
        self._paint_tabs(new)
        today = dt.date.today()
        if str(new.path) in self.shown:
            self.shown[str(new.path)] = new
            if (new.title, subtitle(new, today)) != (note.title, subtitle(note, today)):
                self._fill_rows(today)

    def leave(self) -> bool:
        """Antes de dejar la nota. False si no se pudo guardar y el usuario prefiere seguir en ella."""
        if self.flush():
            return True
        job = self.saved["text"]
        if confirm(self.win, "Hay cambios sin guardar", f"{job.removeprefix('✕ ')}. Si sales ahora, se pierden.",
                   "Salir sin guardar", "Seguir editando"):
            self._dirty, self._drawn = False, None
            return True
        return False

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
                 "Notacora escribirá la nota y la verás aquí.", (FAMILY, 11), C.FG, px(18))):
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
        put(self.hint, text="" if kind else text or "Detección automática desactivada")
        notice = bool(kind or self.app.notice)  # un aviso ocupa el sitio del indicador
        color = C.HEAD if notice else C.HEAD_MARK if self.app.auto else C.HEAD_LINE
        if color != self._dot_color:
            self._dot_color = color
            self.dot.itemconfigure("dot", fill=color)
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
        self._set_filter("all")
        self._fill()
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
        if self.note and self.leave():
            self.app.open_file(str(self.note.path))

    def _edit(self):
        """El Markdown de la nota entera, con los datos de la cabecera."""
        if self.note and self.leave():
            self.app.edit_note(self.note)

    def _copy(self):
        self.flush()
        self.win.clipboard_clear()
        self.win.clipboard_append(library.body(self.note.text))
        self.btn_copy.configure(text="Copiado ✓")
        self.win.after(1500, lambda: self.btn_copy.configure(text="Copiar"))

    def _redo_menu(self):
        if not self.leave():  # se rehace a partir del archivo
            return
        menu = tk.Menu(self.win, tearoff=0)
        path = str(self.note.path)
        for key, t in templates.load_all().items():
            menu.add_command(label=f"Como «{t['name']}»", command=lambda k=key: self.app.redo(path, k))
        menu.add_separator()
        menu.add_command(label="Editar los tipos…", command=self.edit_types)
        self._popup(menu, self.btn_redo)

    @staticmethod
    def _popup(menu: tk.Menu, b: tk.Button):
        try:
            menu.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height())
        finally:
            menu.grab_release()


class Settings:
    """Los ajustes de uso diario; el resto sigue en config.json."""

    def __init__(self, app, parent: tk.Misc, old: Settings | None = None):
        """`old`: los ajustes abiertos con el tema anterior; se sigue donde estaban."""
        self.app = app
        cfg = app.cfg
        w = self.win = tk.Toplevel(parent, bg=C.BG, padx=px(20), pady=px(16))
        w.withdraw()
        w.title("Ajustes de Notacora")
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

        self._label(0, "Detección automática", "Vigila el micrófono y graba sola")
        box = tk.Frame(w, bg=C.BG)
        box.grid(row=0, column=1, sticky="w", pady=px(6))
        ttk.Checkbutton(box, text="Grabar al detectar una reunión (Teams, Zoom…)", variable=self.auto).pack(anchor="w")
        self.browsers_box = ttk.Checkbutton(box, text="También en el navegador (Meet)", variable=self.browsers)
        self.browsers_box.pack(anchor="w", padx=(px(26), 0), pady=(px(6), 0))
        self._label(1, "Tu nombre", "Sustituye a «Yo» en las notas")
        first = ttk.Entry(w, textvariable=self.name, font=FONT, width=38)
        first.grid(row=1, column=1, sticky="ew", pady=px(6))
        self._label(2, "Carpeta de notas", "Las notas anteriores no se mueven")
        row = tk.Frame(w, bg=C.BG)
        row.grid(row=2, column=1, sticky="ew")
        self.folder_box = ttk.Entry(row, textvariable=self.folder, font=FONT)
        self.folder_box.pack(side="left", fill="x", expand=True)
        button(row, "Elegir…", self._browse).pack(side="left", padx=(px(6), 0))
        self.cloud = tk.Label(w, bg=C.BG, fg=C.AMBER, font=SMALL, anchor="w", justify="left", wraplength=px(340))
        self.cloud.grid(row=3, column=1, sticky="ew")
        self.folder.trace_add("write", self._check_cloud)
        self._label(4, "Idioma de las reuniones", "Fijarlo evita errores si siempre es el mismo")
        ttk.Combobox(w, textvariable=self.lang, values=list(self.langs), state="readonly", font=FONT).grid(
            row=4, column=1, sticky="ew", pady=px(6))
        self._label(5, "Tema", "Se aplica al elegirlo")
        themes = ttk.Combobox(w, textvariable=self.theme, values=list(self.themes), state="readonly", font=FONT)
        themes.grid(row=5, column=1, sticky="ew", pady=px(6))
        themes.bind("<<ComboboxSelected>>", self._theme_picked)
        self._label(6, "Modelo de resumen", "En tu equipo o por internet")
        self.models: model_dialog.ModelDialog | None = None
        row = tk.Frame(w, bg=C.BG)
        row.grid(row=6, column=1, sticky="ew", pady=px(6))
        button(row, "Cambiar…", self._change_model).pack(side="right", padx=(px(6), 0))
        self.model = tk.Label(row, bg=C.BG, fg=C.FG, font=FONT, anchor="w", justify="left", wraplength=px(250))
        self.model.pack(side="left", fill="x", expand=True)
        self._show_model()
        for i, (var, text) in enumerate((
                (self.login, "Abrir Notacora al iniciar sesión"),
                (self.audio, "Conservar el audio después de crear la nota")), 7):
            ttk.Checkbutton(w, text=text, variable=var).grid(row=i, column=0, columnspan=2, sticky="w", pady=px(4))
        self.auto.trace_add("write", self._check_auto)
        self._check_auto()
        foot = tk.Frame(w, bg=C.BG)
        foot.grid(row=11, column=0, columnspan=2, sticky="e", pady=(px(14), 0))
        button(foot, "Cancelar", self._cancel).pack(side="left", padx=px(8))
        button(foot, "Guardar", self._save, "primary").pack(side="left")
        self._initial = self._values()
        if old:
            for new_var, old_var in zip(self._vars(), old._vars()):
                new_var.set(old_var.get())
            first = themes
        self._check_cloud()
        title_bar(w)
        w.update_idletasks()
        if old:
            w.geometry(f"+{old.win.winfo_x()}+{old.win.winfo_y()}")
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

    def _vars(self) -> tuple[tk.Variable, ...]:
        """Lo que espera a «Guardar». El tema no: se aplica al elegirlo."""
        return self.name, self.folder, self.lang, self.auto, self.browsers, self.audio, self.login

    def _values(self) -> tuple:
        return tuple(v.get() for v in self._vars())

    def _theme_picked(self, _e):
        try:
            self.app.pick_theme(self.themes[self.theme.get()])
        except OSError as e:
            log.exception("No se pudo guardar el tema")
            messagebox.showerror("Notacora", f"No se pudo guardar el tema:\n{e}", parent=self.win)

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
            self.app.save_settings({"user_name": self.name.get().strip(), "notes_dir": str(folder),
                                    "detect_browsers": self.browsers.get(), "keep_audio": self.audio.get(),
                                    "whisper": {"language": self.langs[self.lang.get()]}})
        except Exception as e:  # noqa: BLE001
            log.exception("No se pudieron guardar los ajustes")
            messagebox.showerror("Notacora", f"No se pudieron guardar los ajustes:\n{e}", parent=self.win)
            return
        if self.auto.get() != self.app.auto:
            self.app.set_auto(self.auto.get())
        self.win.destroy()

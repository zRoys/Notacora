"""Editor de los tipos de reunión: qué apartados tiene el resumen y qué instrucciones recibe el modelo."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from . import templates
from .config import get_logger
from .theme import C, BOLD, FONT, SMALL, button, px, title_bar

log = get_logger("types_dialog")
FIXED, FREE = "Con apartados", "Formato libre: escribo yo el prompt"


class TypesDialog:
    def __init__(self, app, parent: tk.Misc, confirm):
        self.app, self.confirm = app, confirm
        self.key: str | None = None  # None = uno nuevo, todavía sin guardar
        w = self.win = tk.Toplevel(parent, bg=C.BG)
        w.withdraw()
        w.title("Tipos de reunión")
        w.transient(parent)
        w.protocol("WM_DELETE_WINDOW", self.close)
        w.bind("<Escape>", lambda e: self.close())

        left = tk.Frame(w, bg=C.PANEL, padx=px(12), pady=px(12))
        left.pack(side="left", fill="y")
        button(left, "+ Nuevo tipo", self._new).pack(side="bottom", fill="x", pady=(px(10), 0))
        self.list = ttk.Treeview(left, show="tree", selectmode="browse", height=8)
        bar = ttk.Scrollbar(left, command=self.list.yview)
        self.list.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.list.column("#0", width=px(215))
        self.list.pack(fill="both", expand=True)
        self.list.bind("<<TreeviewSelect>>", self._picked)

        f = self.form = tk.Frame(w, bg=C.BG, padx=px(20), pady=px(14))
        f.pack(side="left", fill="both", expand=True)
        f.columnconfigure(1, weight=1)
        self.name = tk.StringVar()
        self.mode = tk.StringVar()
        self.length = tk.StringVar()
        self.blocks = {b: tk.BooleanVar() for b in templates.BLOCKS}
        self._label(0, "Nombre")
        self.name_box = ttk.Entry(f, textvariable=self.name, font=FONT, width=44)
        self.name_box.grid(row=0, column=1, sticky="ew", pady=px(5))
        self._label(1, "Resumen")
        mode = ttk.Combobox(f, textvariable=self.mode, values=[FIXED, FREE], state="readonly", font=FONT)
        mode.grid(row=1, column=1, sticky="ew", pady=px(5))
        mode.bind("<<ComboboxSelected>>", self._mode_changed)
        self.sections = self._text(4)
        sizes = ttk.Combobox(f, textvariable=self.length, values=list(templates.LENGTHS.values()), state="readonly", font=FONT)
        checks = tk.Frame(f, bg=C.BG)
        for b, text in templates.BLOCKS.items():
            ttk.Checkbutton(checks, text=text, variable=self.blocks[b]).pack(side="left", padx=(0, px(12)))
        self.fixed_rows = [(self._label(2, "Apartados", "Uno por línea. Vacío: por temas"), self.sections.master, 2),
                           (self._label(3, "Extensión"), sizes, 3), (self._label(4, "Incluir"), checks, 4)]
        self.focus_label = self._label(5, "Instrucciones", "Qué debe tener en cuenta")
        self.focus = self._text(7)
        self.focus.master.grid(row=5, column=1, sticky="nsew", pady=px(5))
        f.rowconfigure(5, weight=1)
        self.info = tk.Label(f, bg=C.BG, fg=C.MUTED, font=SMALL, anchor="w", justify="left", wraplength=px(500))
        self.info.grid(row=6, column=0, columnspan=2, sticky="ew", pady=(px(6), 0))
        self.status = tk.Label(f, bg=C.BG, fg=C.FG, font=FONT, anchor="w", justify="left", wraplength=px(500))
        self.status.grid(row=7, column=0, columnspan=2, sticky="ew", pady=(px(4), 0))
        foot = tk.Frame(f, bg=C.BG)
        foot.grid(row=8, column=0, columnspan=2, sticky="ew", pady=(px(8), 0))
        button(foot, "Guardar", self._save, "primary").pack(side="right")
        button(foot, "Cerrar", self.close).pack(side="right", padx=px(8))
        self.btn_remove = button(foot, "", self._remove)

        for field in (self.name_box, self.sections, self.focus):  # al corregir, el aviso ya no hace falta
            field.bind("<KeyPress>", lambda e: self.status.configure(text=""), add="+")
        self._fill(app.template if app.template in templates.load_all() else templates.DEFAULT)
        title_bar(w)
        w.geometry(f"{px(860)}x{px(600)}")
        w.minsize(px(760), px(560))
        w.update_idletasks()
        w.deiconify()
        w.lift()
        w.wait_visibility()
        w.grab_set()
        self.list.focus_force()

    # ------------------------------------------------------------ formulario
    def _label(self, row: int, text: str, hint: str = "") -> tk.Frame:
        box = tk.Frame(self.form, bg=C.BG)
        box.grid(row=row, column=0, sticky="nw", padx=(0, px(14)), pady=px(8))
        tk.Label(box, text=text, bg=C.BG, fg=C.FG, font=BOLD, anchor="w").pack(fill="x")
        if hint:
            tk.Label(box, text=hint, bg=C.BG, fg=C.MUTED, font=SMALL, anchor="w", justify="left", wraplength=px(130)).pack(fill="x")
        return box

    def _text(self, height: int) -> tk.Text:
        box = tk.Frame(self.form, bg=C.BG)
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

    @staticmethod
    def _put(box: tk.Text, text: str):
        box.delete("1.0", "end")
        box.insert("1.0", text)
        box.edit_reset()

    def _fill(self, select: str):
        types = templates.load_all()
        self.list.delete(*self.list.get_children())
        for key, t in types.items():
            mark = "" if not templates.is_custom(key) else "\nModificado" if key in templates.BUILTIN else "\nCreado por ti"
            self.list.insert("", "end", iid=key, text=t["name"] + mark)
        self.list.selection_set(select)
        self.list.focus(select)
        self.list.see(select)
        self._load(select, types[select])

    def _load(self, key: str | None, t: dict):
        self.key = key
        self.name.set(t["name"])
        self.mode.set(FREE if t["free"] else FIXED)
        self.length.set(templates.LENGTHS[t["length"]])
        for b, var in self.blocks.items():
            var.set(b not in t["hide"])
        self._put(self.sections, "\n".join(t["sections"]))
        self._put(self.focus, templates.text(t))
        self.status.configure(text="")
        self._show_mode()
        self.btn_remove.pack_forget()
        if key and templates.is_custom(key):
            self.btn_remove.configure(text="Volver al original" if key in templates.BUILTIN else "Borrar tipo…")
            self.btn_remove.pack(side="left")
        self._initial = self._values()

    def _show_mode(self):
        free = self.mode.get() == FREE
        for label, field, row in self.fixed_rows:
            if free:
                label.grid_remove()
                field.grid_remove()
            else:
                label.grid()
                field.grid(row=row, column=1, sticky="ew", pady=px(5))
        title, hint = self.focus_label.winfo_children()
        title.configure(text="Prompt" if free else "Instrucciones")
        hint.configure(text="Tú decides el formato completo" if free else "Qué debe tener en cuenta")
        self.info.configure(text=(
            "El modelo seguirá este prompt y escribirá la nota como pidas. Escriba solo añade la transcripción, el idioma y que "
            "no invente datos. Las líneas «- [ ]» serán pendientes que puedes marcar. Con modelos pequeños, cuanto más corto y claro, mejor."
            if free else "Escribe las instrucciones como se las darías a una persona. Para ver el resultado, abre una nota y pulsa "
            "«Rehacer resumen…»: se crea otra nota y la original no cambia."))

    def _mode_changed(self, _e):
        self.status.configure(text="")
        if self.mode.get() == FREE and not self.focus.get("1.0", "end").strip():
            self._put(self.focus, templates.FREE_EXAMPLE)  # algo de donde partir
        self._show_mode()

    def _values(self) -> dict:
        lengths = {v: k for k, v in templates.LENGTHS.items()}
        return {"name": self.name.get().strip(), "free": self.mode.get() == FREE, "length": lengths[self.length.get()],
                "sections": [s.strip() for s in self.sections.get("1.0", "end").split("\n") if s.strip()],
                "hide": [b for b, var in self.blocks.items() if not var.get()], "focus": self.focus.get("1.0", "end").strip()}

    # --------------------------------------------------------------- acciones
    def _discard_ok(self) -> bool:
        return self._values() == self._initial or self.confirm(
            self.win, "Hay cambios sin guardar", "Si sigues, este tipo de reunión se queda como estaba.", "Perder los cambios", "Seguir editando")

    def _picked(self, _e):
        picked = self.list.selection()
        if not picked or picked[0] == self.key:
            return
        if self._discard_ok():
            self._load(picked[0], templates.load_all()[picked[0]])
        elif self.key:
            self.list.selection_set(self.key)
        else:
            self.list.selection_set(())

    def _new(self):
        if self._discard_ok():
            self.list.selection_set(())
            self._load(None, dict(templates.EMPTY))
            self.name_box.focus_set()

    def _error(self, text: str, field: tk.Widget):
        self.status.configure(text=f"✕ {text}", fg=C.RED)
        field.focus_set()

    def _save(self):
        data = self._values()
        same = [k for k, t in templates.load_all().items() if t["name"].lower() == data["name"].lower() and k != self.key]
        if not data["name"]:
            return self._error("Ponle un nombre", self.name_box)
        if same:  # en los menús no se distinguirían
            return self._error("Ya hay otro tipo con ese nombre", self.name_box)
        if data["free"] and not data["focus"]:
            return self._error("Escribe el prompt: di qué quieres en la nota y en qué orden", self.focus)
        if len(data["focus"]) > templates.MAX_FOCUS:
            return self._error(f"El texto es demasiado largo: {len(data['focus'])} caracteres de {templates.MAX_FOCUS}", self.focus)
        if len(data["sections"]) > templates.MAX_SECTIONS:
            return self._error(f"Como máximo, {templates.MAX_SECTIONS} apartados", self.sections)
        key = self.key or templates.new_key(data["name"])
        try:
            templates.save(key, data)
        except OSError as e:
            log.exception("No se pudo guardar el tipo de reunión")
            return self._error(f"No se pudo guardar: {e.strerror or e}", self.name_box)
        self._fill(key)
        self._changed()
        self.status.configure(text="✓ Guardado", fg=C.GREEN)

    def _remove(self):
        original = self.key in templates.BUILTIN
        if not self.confirm(self.win, "¿Volver al original?" if original else f"¿Borrar «{self.name.get()}»?",
                            "Se pierden los cambios que hiciste en este tipo." if original else "Las notas que ya creaste con él no cambian.",
                            "Volver al original" if original else "Borrar", "Cancelar"):
            return
        try:
            templates.remove(self.key)
        except OSError as e:
            log.exception("No se pudo borrar el tipo de reunión")
            return self._error(f"No se pudo borrar: {e.strerror or e}", self.name_box)
        if not original and self.app.template == self.key:
            self.app.set_template(templates.DEFAULT)
        self._fill(self.key if original else templates.DEFAULT)
        self._changed()

    def _changed(self):
        if self.app.window.visible:
            self.app.window.refresh_state()

    def close(self):
        if self._discard_ok():
            self.win.destroy()

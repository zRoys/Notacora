"""Editor de una nota guardada: corregir o añadir texto, también en la transcripción."""
from __future__ import annotations

import tkinter as tk

from . import library
from .config import get_logger
from .theme import C, BOLD, FONT, SMALL, button, px, text_box, title_bar

log = get_logger("edit_dialog")


class EditDialog:
    def __init__(self, app, note: library.Note, confirm):
        """Cuelga de la raíz y no de la ventana principal: así sobrevive a un cambio de tema."""
        self.app, self.note, self.confirm = app, note, confirm
        w = self.win = tk.Toplevel(app.root, bg=C.BG, padx=px(20), pady=px(14))
        w.withdraw()
        w.title(f"Editar: {note.title}")
        w.protocol("WM_DELETE_WINDOW", self.close)
        w.bind("<Escape>", lambda e: self.close())
        w.bind("<Control-s>", lambda e: self._save())

        foot = tk.Frame(w, bg=C.BG)
        foot.pack(side="bottom", fill="x", pady=(px(10), 0))
        button(foot, "Guardar", self._save, "primary").pack(side="right")
        button(foot, "Cancelar", self.close).pack(side="right", padx=px(8))
        self.status = tk.Label(foot, bg=C.BG, fg=C.RED, font=FONT, anchor="w", justify="left", wraplength=px(520))
        self.status.pack(side="left", fill="x", expand=True)

        panes = tk.PanedWindow(w, orient="vertical", bg=C.BG, bd=0, sashwidth=px(8))
        panes.pack(fill="both", expand=True)
        self.body = self._field(panes, "Nota", "La primera línea es el título. «## » empieza un apartado y «- [ ] » un pendiente.")
        self.transcript: tk.Text | None = None
        if library.segments(note.text):
            self.transcript = self._field(panes, "Transcripción", "Para añadir una intervención: [minuto:segundo] Nombre: texto")
            self.transcript.insert("1.0", library.transcript(note.text))
            self.transcript.edit_reset()
        self.body.insert("1.0", library.body(note.text).rstrip("\n"))
        self.body.edit_reset()
        self._initial = self._values()

        title_bar(w)
        w.geometry(f"{px(820)}x{px(640)}")
        w.minsize(px(520), px(420))
        w.update_idletasks()
        w.deiconify()
        w.lift()
        w.focus_force()
        self.body.mark_set("insert", "1.0")
        self.body.focus_set()

    def _field(self, panes: tk.PanedWindow, title: str, hint: str) -> tk.Text:
        f = tk.Frame(panes, bg=C.BG)
        head = tk.Frame(f, bg=C.BG)
        head.pack(fill="x", pady=(0, px(4)))
        tk.Label(head, text=title, bg=C.BG, fg=C.FG, font=BOLD).pack(side="left")
        tk.Label(head, text=hint, bg=C.BG, fg=C.MUTED, font=SMALL, anchor="w").pack(side="left", padx=px(10))
        box = text_box(f, 8)
        box.master.pack(fill="both", expand=True)
        box.bind("<KeyPress>", lambda e: self.status.configure(text=""), add="+")
        panes.add(f, minsize=px(130), stretch="always")
        return box

    def _values(self) -> tuple[str, str | None]:
        return self.body.get("1.0", "end-1c"), self.transcript.get("1.0", "end-1c") if self.transcript else None

    def _error(self, text: str):
        self.status.configure(text=f"✕ {text}")

    def _save(self):
        values = self._values()
        if values == self._initial:
            return self.win.destroy()
        body, transcript = values
        try:
            text = library.edited(self.note.text, body, transcript if transcript != self._initial[1] else None)
        except ValueError as e:
            return self._error(str(e))
        try:
            if not library.replace(self.note.path, text, expected=self.note.text):
                if not self.confirm(self.win, "La nota cambió mientras la editabas",
                                    "Se modificó en otra ventana o programa. Si guardas, se pierden esos otros cambios.",
                                    "Guardar mi versión", "Seguir editando"):
                    return
                library.replace(self.note.path, text)
        except UnicodeDecodeError:
            return self._error("El archivo no está en UTF-8. Ábrelo con otro programa y guárdalo como UTF-8.")
        except (OSError, UnicodeEncodeError) as e:
            log.exception("No se pudo guardar la nota")
            return self._error(f"No se pudo guardar: {getattr(e, 'strerror', None) or e}")
        self.win.destroy()
        if self.app.window.visible:
            self.app.window.refresh()

    def close(self) -> bool:
        """False si el usuario prefiere seguir editando."""
        if self._values() != self._initial and not self.confirm(
                self.win, "Hay cambios sin guardar", "Si cierras ahora, la nota se queda como estaba.",
                "Cerrar sin guardar", "Seguir editando"):
            return False
        self.win.destroy()
        return True

"""Elegir con qué modelo se escriben los resúmenes: en este equipo o por internet."""
from __future__ import annotations

import threading
import time
import tkinter as tk
import webbrowser
from tkinter import ttk

from . import cloud, keys, llm, model_check
from .config import IS_WIN, get_logger
from .theme import C, BOLD, FONT, SMALL, button, px, title_bar

log = get_logger("model_dialog")
LOCAL = "En este equipo, con Ollama (privado)"


def describe(cfg: dict) -> str:
    """El modelo en uso, para Ajustes."""
    ccfg = cfg.get("cloud") or {}
    if ccfg.get("provider"):
        return f"{cloud.label(ccfg)} · {ccfg.get('model', '')}"
    return "Ninguno: notas sin resumen" if cfg["llm"].get("mode") == "none" else f"En este equipo · {cfg['llm']['model']}"


class ModelDialog:
    def __init__(self, app, parent: tk.Misc, on_saved):
        self.app, self.on_saved = app, on_saved
        self.server: llm.Ollama | None = None
        self.closed = self.busy = False
        ccfg = app.cfg.get("cloud") or {}
        w = self.win = tk.Toplevel(parent, bg=C.BG, padx=px(20), pady=px(16))
        w.withdraw()
        w.title("Modelo para los resúmenes")
        w.resizable(False, False)
        w.transient(parent)
        w.bind("<Escape>", lambda e: self.close())
        w.protocol("WM_DELETE_WINDOW", self.close)
        w.columnconfigure(1, weight=1)
        self.places = {LOCAL: "", **{name: key for key, (name, _, _) in cloud.PROVIDERS.items()}}
        self.place = tk.StringVar(value=next(n for n, k in self.places.items() if k == ccfg.get("provider", "")))
        self.url = tk.StringVar(value=ccfg.get("url", ""))
        self.key = tk.StringVar()
        self.model = tk.StringVar()
        self.names: list[str] = []

        self._label(0, "Dónde")
        self.place_box = ttk.Combobox(w, textvariable=self.place, values=list(self.places), state="readonly", font=FONT, width=44)
        self.place_box.grid(row=0, column=1, sticky="ew", pady=px(6))
        self.place_box.bind("<<ComboboxSelected>>", self._place_changed)
        self.url_row = (self._label(1, "Dirección"), ttk.Entry(w, textvariable=self.url, font=FONT))
        key_row = tk.Frame(w, bg=C.BG)
        self.key_box = ttk.Entry(key_row, textvariable=self.key, font=FONT, show="•")
        self.key_box.pack(side="left", fill="x", expand=True)
        self.get_key = button(key_row, "Conseguir clave", self._open_keys)
        self.key_row = (self._label(2, "Clave (API key)"), key_row)
        self._label(3, "Modelo")
        row = tk.Frame(w, bg=C.BG)
        row.grid(row=3, column=1, sticky="ew", pady=px(6))
        self.model_box = ttk.Combobox(row, textvariable=self.model, font=FONT, postcommand=self._filter)
        self.model_box.pack(side="left", fill="x", expand=True)
        self.btn_list = button(row, "Ver lista", self._list)
        self.btn_list.pack(side="left", padx=(px(6), 0))
        self.info = tk.Label(w, bg=C.BG, fg=C.MUTED, font=SMALL, anchor="w", justify="left", wraplength=px(500))
        self.info.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(px(8), 0))
        self.status = tk.Label(w, bg=C.BG, fg=C.FG, font=FONT, anchor="w", justify="left", wraplength=px(500))
        self.status.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(px(8), 0))
        foot = tk.Frame(w, bg=C.BG)
        foot.grid(row=6, column=0, columnspan=2, sticky="e", pady=(px(14), 0))
        button(foot, "Cancelar", self.close).pack(side="left", padx=px(8))
        self.btn_save = button(foot, "Probar y guardar", self._save, "primary")
        self.btn_save.pack(side="left")
        self._place_changed()
        title_bar(w)
        w.update_idletasks()
        w.deiconify()
        w.lift()
        w.wait_visibility()
        w.grab_set()  # Ajustes espera debajo
        self.place_box.focus_force()

    def _label(self, row: int, text: str) -> tk.Label:
        label = tk.Label(self.win, text=text, bg=C.BG, fg=C.FG, font=BOLD, anchor="w")
        label.grid(row=row, column=0, sticky="w", padx=(0, px(18)), pady=px(6))
        return label

    @property
    def provider(self) -> str:
        return self.places[self.place.get()]

    def _place_changed(self, _e=None):
        provider, saved = self.provider, self.app.cfg.get("cloud") or {}
        for (label, field), row, shown in ((self.url_row, 1, provider == "custom"), (self.key_row, 2, bool(provider))):
            if shown:
                label.grid()
                field.grid(row=row, column=1, sticky="ew", pady=px(6))
            else:
                label.grid_remove()
                field.grid_remove()
        self.names = []
        self.status.configure(text="")
        if provider:
            self.key.set(keys.get(provider))
            self.model.set(saved.get("model", "") if saved.get("provider") == provider else "")
            stored = "cifrada en este equipo" if IS_WIN else "en este equipo, en un archivo que solo tú puedes leer"
            text = ("⚠ El texto de tus reuniones y tus apuntes se enviarán a este servicio para escribir el resumen. "
                    f"El audio no sale de tu equipo. La clave se guarda {stored}. El servicio puede cobrarte por el uso.")
            if self.app.cfg["llm"].get("mode") != "none":
                text += " Si falla, se usará el modelo de tu equipo."
            if cloud.PROVIDERS[provider][2]:
                self.get_key.pack(side="left", padx=(px(6), 0))
            else:
                self.get_key.pack_forget()
        else:
            self.names = list(model_check.LLM_CATALOG)
            self.model.set(self.app.cfg["llm"].get("model", ""))
            text = ("Nada sale de tu equipo. Puedes escribir cualquier modelo de ollama.com/library, por ejemplo "
                    "llama3.2:3b; si no lo tienes, se descarga. Cuanto más grande, más memoria necesita.")
        self.info.configure(text=text, fg=C.AMBER if provider else C.MUTED)

    def _filter(self):
        """La lista enseña solo lo que coincide con lo escrito: OpenRouter tiene cientos."""
        typed = self.model.get().strip().lower()
        found = [n for n in self.names if typed in n.lower()]
        self.model_box["values"] = self.names if typed in self.names or not found else found

    def _open_keys(self):
        webbrowser.open(cloud.PROVIDERS[self.provider][2])

    def _ccfg(self) -> dict:
        url = cloud.normalize_url(self.url.get()) if self.provider == "custom" else ""
        return {"provider": self.provider, "model": self.model.get().strip(), "url": url}

    # ------------------------------------------------- trabajo en segundo plano
    def _say(self, text: str, color: str = ""):
        if not self.closed:
            self.status.configure(text=text, fg=color or C.FG)

    def _run(self, text: str, work, done):
        """`work` corre en otro hilo; `done(resultado)`, en la interfaz si la ventana sigue abierta."""
        if self.busy:
            return
        self._set_busy(True)
        self._say(text)
        post = self.app.events.put

        def finish(result, error):
            if self.closed:
                return
            self._set_busy(False)
            if error:
                self._say(f"✕ {error}", C.RED)
            else:
                done(result)

        def thread():
            result, error = None, ""
            try:
                result = work(lambda t: post(lambda: self._say(t)))
            except model_check.Cancelled:
                return
            except Exception as e:  # noqa: BLE001
                if self.closed:
                    return
                if not isinstance(e, cloud.CloudError):
                    log.exception("Falló la prueba del modelo")
                error = model_check.explain(e)
            post(lambda: finish(result, error))

        threading.Thread(target=thread, daemon=True).start()

    def _set_busy(self, busy: bool):
        self.busy = busy
        for b in (self.btn_save, self.btn_list):
            b.configure(state="disabled" if busy else "normal")
        for box, normal in ((self.place_box, "readonly"), (self.model_box, "normal"), (self.key_box, "normal"),
                            (self.url_row[1], "normal")):
            box.configure(state="disabled" if busy else normal)

    def _with_ollama(self, fn):
        if self.app.processing:
            raise cloud.CloudError("Espera a que termine la nota en curso")
        server = self.server = llm.Ollama(model_check.local_config(self.app.cfg["llm"]))
        try:
            server.start()
            return fn(server)
        finally:
            while self.app.processing and not self.closed:  # una nota empezó mientras tanto y lo está usando
                time.sleep(1)
            server.stop()

    def _list(self):
        if self.provider:
            try:
                client = cloud.Cloud(self._ccfg(), self.key.get())
            except cloud.CloudError as e:
                return self._say(f"✕ {e}", C.RED)
            work = lambda say: client.models()  # noqa: E731
        else:
            work = lambda say: self._with_ollama(model_check.local_names)  # noqa: E731

        def done(names):
            self.names = names
            self._say(f"{len(names)} modelos. Escribe parte del nombre y abre la lista para filtrar.")
            self.model_box.focus_set()

        self._run("Consultando los modelos…", work, done)

    def _save(self):
        if not self.provider:
            model, on_cpu = self.model.get().strip(), self.app.cfg["whisper"]["device"] == "cpu"
            self._run("Preparando Ollama…", lambda say: self._with_ollama(
                lambda server: model_check.check_local(server, model, on_cpu, say, lambda: self.closed)),
                lambda changes: self._saved({"llm": changes, "cloud": {"provider": ""}}))
            return
        key = self.key.get().strip()
        try:
            ccfg = self._ccfg()
        except cloud.CloudError as e:
            return self._say(f"✕ {e}", C.RED)

        def done(_):
            try:
                keys.put(ccfg["provider"], key)
            except OSError as e:
                log.exception("No se pudo guardar la clave")
                return self._say(f"✕ No se pudo guardar la clave: {e.strerror or e}", C.RED)
            self._saved({"cloud": ccfg})

        self._run("Probando con una conversación inventada…", lambda say: model_check.check_cloud(ccfg, key), done)

    def _saved(self, changes: dict):
        try:
            self.app.save_settings(changes)
        except Exception as e:  # noqa: BLE001
            log.exception("No se pudo guardar el modelo")
            return self._say(f"✕ No se pudo guardar: {e}", C.RED)
        self.close()
        self.on_saved()

    def close(self):
        """También cancela una descarga: Ollama conserva lo bajado y continúa la próxima vez."""
        if self.closed:
            return
        self.closed = True
        if self.busy and self.server and not self.app.processing:
            self.server.stop()
        self.win.destroy()

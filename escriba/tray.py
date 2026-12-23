"""Icono junto al reloj (Windows): abre la ventana y permite grabar o salir sin tener nada fijo en pantalla."""
from __future__ import annotations

from .config import IS_WIN, get_logger

log = get_logger("tray")
COLORS = {"idle": "#15803d", "rec": "#d9363e", "busy": "#f5a623"}  # fijos: es la marca, no el tema
TITLES = {"idle": "Escriba", "rec": "Escriba · grabando", "busy": "Escriba · creando la nota"}


def draw(color: str, size: int = 64):
    """Micrófono blanco sobre un cuadro de color. Se dibuja grande y se reduce para suavizar los bordes."""
    from PIL import Image, ImageDraw

    im = Image.new("RGBA", (256, 256))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((8, 8, 248, 248), 56, fill=color)
    d.rounded_rectangle((98, 44, 158, 146), 30, fill="white")
    d.arc((70, 74, 186, 178), 0, 180, fill="white", width=16)
    d.line((128, 176, 128, 208), fill="white", width=16)
    d.line((92, 208, 164, 208), fill="white", width=16)
    return im.resize((size, size), Image.LANCZOS)


class Tray:
    """pystray atiende el icono en su propio hilo: cada acción pasa por `app.events` para tocar Tk solo desde el suyo."""

    def __init__(self, app):
        import pystray

        def item(text, action, **kw):
            return pystray.MenuItem(text, lambda *_: app.events.put(action), **kw)

        self._shown = None
        self.icon = pystray.Icon("escriba", draw(COLORS["idle"]), TITLES["idle"], pystray.Menu(
            item("Abrir Escriba", lambda: app.window.show(), default=True),  # también con un clic
            item(lambda _: "Terminar grabación" if app.rec else "Grabar",
                 lambda: app.manual_stop() if app.rec else app.manual_start()),
            pystray.Menu.SEPARATOR,
            item("Detectar reuniones automáticamente", lambda: app.set_auto(not app.auto), checked=lambda _: app.auto),
            item("Ajustes…", lambda: app.open_settings()),
            pystray.Menu.SEPARATOR,
            item(lambda _: "Salir de Escriba" if app.can_quit() else "Salir (espera a que termine)",
                 lambda: app.quit(), enabled=lambda _: app.can_quit())))
        self.icon.run_detached()

    def refresh(self, state: str, *menu_state):
        """`menu_state`: lo demás de lo que depende el menú; solo se redibuja si algo cambió."""
        key = (state, *menu_state)
        if key != self._shown:
            self._shown = key
            self.icon.icon, self.icon.title = draw(COLORS[state]), TITLES[state]
            self.icon.update_menu()

    def notify(self, text: str):
        self.icon.notify(text, "Escriba")

    def stop(self):
        self.icon.stop()


def create(app) -> Tray | None:
    """None si no hay icono (Linux o falta pystray): entonces el modo manual conserva el botón flotante."""
    if not IS_WIN:
        return None
    try:
        return Tray(app)
    except Exception:  # noqa: BLE001  (sin icono la app debe seguir siendo accesible)
        log.exception("No se pudo crear el icono junto al reloj")
        return None

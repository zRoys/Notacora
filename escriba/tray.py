"""Icono junto al reloj (Windows): abre la ventana y permite grabar o salir sin tener nada fijo en pantalla."""
from __future__ import annotations

from .config import IS_WIN, get_logger
from .theme import LOGO

log = get_logger("tray")
# (cuadro, barras). Fijos: es la marca, no el tema
COLORS = {"idle": ("#101216", "#78e5aa"), "rec": ("#d9363e", "#ffffff"), "busy": ("#f5a623", "#101216")}
TITLES = {"idle": "Notacora", "rec": "Notacora · grabando", "busy": "Notacora · creando la nota"}


def draw(state: str = "idle", size: int = 64):
    """El logo sobre un cuadro. Las barras caen en píxeles enteros para que se distingan también a 16 px."""
    from PIL import Image, ImageDraw

    k = 8  # se dibuja a este tamaño y se reduce, para suavizar las curvas
    back, front = COLORS[state]
    im = Image.new("RGBA", (size * k, size * k))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, size * k - 1, size * k - 1), size * k * 0.22, fill=back)
    step = max(2, round(size * 0.13))
    bar = max(1, round(step * 0.55))
    left = (size - step * (len(LOGO) - 1) - bar) // 2
    for i, part in enumerate(LOGO):
        half = max(1, round(size * 0.33 * part))
        x, top, bottom = left + i * step, size // 2 - half, size // 2 + half
        d.rounded_rectangle((x * k, top * k, (x + bar) * k - 1, bottom * k - 1), bar * k / 2 if bar > 1 else 0, fill=front)
    return im.resize((size, size), Image.BOX)


class Tray:
    """pystray atiende el icono en su propio hilo: cada acción pasa por `app.events` para tocar Tk solo desde el suyo."""

    def __init__(self, app):
        import pystray

        def item(text, action, **kw):
            return pystray.MenuItem(text, lambda *_: app.events.put(action), **kw)

        self._shown = None
        self.icon = pystray.Icon("escriba", draw(), TITLES["idle"], pystray.Menu(
            item("Abrir Notacora", lambda: app.window.show(), default=True),  # también con un clic
            item(lambda _: "Terminar grabación" if app.rec else "Grabar",
                 lambda: app.manual_stop() if app.rec else app.manual_start()),
            pystray.Menu.SEPARATOR,
            item("Detectar reuniones automáticamente", lambda: app.set_auto(not app.auto), checked=lambda _: app.auto),
            item("Ajustes…", lambda: app.open_settings()),
            pystray.Menu.SEPARATOR,
            item(lambda _: "Salir de Notacora" if app.can_quit() else "Salir (espera a que termine)",
                 lambda: app.quit(), enabled=lambda _: app.can_quit())))
        self.icon.run_detached()

    def refresh(self, state: str, *menu_state):
        """`menu_state`: lo demás de lo que depende el menú; solo se redibuja si algo cambió."""
        key = (state, *menu_state)
        if key != self._shown:
            self._shown = key
            self.icon.icon, self.icon.title = draw(state), TITLES[state]
            self.icon.update_menu()

    def notify(self, text: str):
        self.icon.notify(text, "Notacora")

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

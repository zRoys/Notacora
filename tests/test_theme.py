"""Que ningún tema sea ilegible: contraste mínimo de WCAG AA en todas las combinaciones que usa la interfaz."""
import pytest

pytest.importorskip("tkinter")

from escriba import config, theme  # noqa: E402


def contrast(a: str, b: str) -> float:
    def light(c):
        parts = [int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = (p / 12.92 if p <= 0.03928 else ((p + 0.055) / 1.055) ** 2.4 for p in parts)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    hi, lo = sorted((light(a), light(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


PAIRS = [(4.5, "FG", b) for b in ("BG", "PANEL", "FIELD", "SOFT", "LINE", "SELECTED", "HIT")]
PAIRS += [(4.5, "HEAD_FG", "HEAD"), (4.5, "HEAD_FG", "HEAD_LINE"), (4.5, "HEAD_MUTED", "HEAD"), (3, "HEAD_MARK", "HEAD")]
PAIRS += [(3, "ICON", b) for b in ("SOFT", "FIELD", "PANEL")]
PAIRS += [(4.5, "MUTED", b) for b in ("BG", "PANEL")]
PAIRS += [(4.5, "white", b) for b in ("ACTION", "ACTION_HOVER", "RED_HOVER")]
PAIRS += [(3.5, "white", "RED_BTN")]  # rojo de grabar elegido por diseño; el texto va en negrita
PAIRS += [(4.5, "RED", b) for b in ("BG", "PANEL")] + [(4.5, "AMBER", b) for b in ("BG", "PANEL")]
PAIRS += [(3, "CONTROL", b) for b in ("BG", "PANEL", "FIELD")]  # bordes de campos
PAIRS += [(3, "ACCENT", b) for b in ("BG", "PANEL", "FIELD", "SOFT")]  # foco
PAIRS += [(3, "DISABLED", b) for b in ("BG", "SOFT", "FIELD")]
PAIRS += [(3, "GREEN", "PANEL"), (3, "GREEN", "LINE"), (3, "BLUE", "LINE")]


@pytest.mark.parametrize("key", theme.PALETTES)
def test_every_theme_is_readable(key):
    p = {**theme.PALETTES[key], "white": "#ffffff"}
    low = [f"{a} sobre {b}: {contrast(p[a], p[b]):.2f} < {least}" for least, a, b in PAIRS
           if contrast(p[a], p[b]) < least]
    assert not low


def test_white_and_green_is_the_main_theme_and_unknown_names_fall_back_to_it():
    assert config.DEFAULTS["theme"] == theme.DEFAULT == "verde"
    theme.use("oscuro")
    assert theme.C.dark
    theme.use("no-existe")
    assert theme.C.name == "Blanco y verde"

"""Vuelve a crear assets/escriba.ico a partir del logo (escriba/tray.py). Necesita Pillow."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from escriba.tray import draw  # noqa: E402

SIZES = (256, 64, 48, 40, 32, 24, 20, 16)
images = [draw(size=s) for s in SIZES]
images[0].save(ROOT / "assets" / "escriba.ico", sizes=[(s, s) for s in SIZES], append_images=images[1:])

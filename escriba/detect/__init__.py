"""Detección de reuniones: ¿qué app está usando el micrófono ahora mismo?"""
from __future__ import annotations

from ..config import IS_LINUX, IS_WIN

if IS_WIN:
    from .windows import apps_using_mic
elif IS_LINUX:
    from .linux import apps_using_mic
else:  # macOS: aún no soportado
    def apps_using_mic() -> list[str]:
        return []


def match_app(users: list[str], cfg: dict) -> str | None:
    apps = dict(cfg["apps"])
    if cfg.get("detect_browsers"):
        apps.update(cfg.get("browser_apps", {}))
    low = [u.lower() for u in users]
    for app, patterns in apps.items():
        if any(p.lower() in u for u in low for p in patterns):
            return app
    return None


def meeting_app(cfg: dict) -> str | None:
    return match_app(apps_using_mic(), cfg)

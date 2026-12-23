"""Rutas por sistema operativo y configuración del usuario.

La configuración vive fuera del repositorio (en la carpeta de datos del usuario),
así el código se puede actualizar con `git pull` sin perder los ajustes.
"""
from __future__ import annotations

import copy
import json
import logging
import os
import subprocess
import sys
from pathlib import Path

APP_NAME = "Escriba"  # nombre interno: es el de la carpeta de datos, así que no cambia con la marca
IS_WIN = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")
SAMPLE_RATE = 16000  # Whisper trabaja a 16 kHz mono


def _default_data_dir() -> Path:
    if IS_WIN:
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / APP_NAME
    if IS_MAC:
        return Path.home() / "Library" / "Application Support" / APP_NAME
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "escriba"


def documents_dir() -> Path:
    """Carpeta Documentos real (en Windows puede estar redirigida a OneDrive)."""
    if IS_WIN:
        try:
            import ctypes
            from ctypes import wintypes
            from uuid import UUID

            class GUID(ctypes.Structure):
                _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                            ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

            u = UUID("{FDD39AD0-238F-46AF-ADB4-6C85480369C7}")  # FOLDERID_Documents
            g = GUID(u.fields[0], u.fields[1], u.fields[2],
                     (ctypes.c_ubyte * 8).from_buffer_copy(u.bytes[8:]))
            p = ctypes.c_wchar_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(p)) == 0:
                path = Path(p.value)
                ctypes.windll.ole32.CoTaskMemFree(p)
                return path
        except Exception:  # noqa: BLE001
            pass
    elif IS_LINUX:
        try:
            out = subprocess.run(["xdg-user-dir", "DOCUMENTS"], capture_output=True, text=True, timeout=5)
            if out.returncode == 0 and out.stdout.strip() and Path(out.stdout.strip()) != Path.home():
                return Path(out.stdout.strip())
        except Exception:  # noqa: BLE001
            pass
    return Path.home() / "Documents"


_CLOUD_FOLDERS = ("onedrive", "dropbox", "google drive", "googledrive", "icloud")


def is_cloud_path(path) -> bool:
    """¿La carpeta está dentro de una que se sincroniza con la nube (OneDrive, Dropbox…)?"""
    text = str(path).replace("\\", "/").rstrip("/").lower() + "/"
    for var in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        root = os.environ.get(var, "").replace("\\", "/").rstrip("/").lower()
        if root and text.startswith(root + "/"):
            return True
    return any(part.startswith(_CLOUD_FOLDERS) for part in text.split("/"))


def default_notes_dir() -> Path:
    """Documentos/Reuniones; si Documentos se sincroniza con la nube, ~/Reuniones (solo en este equipo)."""
    docs = documents_dir()
    return (Path.home() if is_cloud_path(docs) else docs) / "Reuniones"


DATA_DIR = Path(os.environ.get("ESCRIBA_HOME") or _default_data_dir())
CONFIG_PATH = DATA_DIR / "config.json"
SESSIONS_DIR = DATA_DIR / "sessions"
MODELS_DIR = DATA_DIR / "models"
LOG_PATH = DATA_DIR / "escriba.log"

if IS_WIN:
    _APPS = {
        "Teams": ["MSTeams_", "ms-teams", "\\teams.exe"],
        "Zoom": ["zoom.exe"],
        "Webex": ["webex", "CiscoCollabHost"],
        "Slack": ["slack.exe"],
        "Discord": ["discord.exe"],
    }
    _BROWSERS = ["chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe"]
else:
    _APPS = {
        "Teams": ["teams-for-linux", "teams"],
        "Zoom": ["zoom"],
        "Webex": ["webex"],
        "Slack": ["slack"],
        "Discord": ["discord"],
    }
    _BROWSERS = ["chrome", "chromium", "firefox", "msedge", "brave", "opera", "vivaldi"]

DEFAULTS: dict = {
    "version": 1,
    "user_name": "",
    "notes_dir": str(default_notes_dir()),
    "format": "md",
    "theme": "oscuro",  # colores: ver PALETTES en theme.py
    "template": "general",  # tipo de reunión por defecto (ver templates.py)
    "auto_detect": True,  # False = no vigilar el micrófono; grabar solo con el botón "Grabar"
    "apps": _APPS,
    "browser_apps": {"Navegador (Meet / Teams web)": _BROWSERS},
    "detect_browsers": False,
    "poll_seconds": 1.5,
    "start_after_seconds": 3,
    "stop_after_seconds": 10,
    "min_meeting_seconds": 20,
    "keep_audio": False,
    "whisper": {
        "model": "small",
        "device": "cpu",
        "compute_type": "int8",
        "beam_size": 1,
        "cpu_threads": 0,
        "language": None,
    },
    "llm": {
        "mode": "native",  # native | wsl | none
        "url": "http://127.0.0.1:11434",
        "binary": "",
        "wsl_distro": "Ubuntu",
        "model": "qwen2.5:3b",
        "num_ctx": 8192,
        "options": {},
    },
    "cloud": {  # opcional: escribir el resumen con un servicio por internet (ver cloud.py). La clave va aparte
        "provider": "",  # vacío = en este equipo, con lo que diga "llm"
        "model": "",
        "url": "",
    },
    "profile": {},
}


def merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) and k not in ("apps", "options") else v
    return out


def load() -> dict:
    cfg = copy.deepcopy(DEFAULTS)
    if CONFIG_PATH.exists():
        cfg = merge(cfg, json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
    return cfg


def save(cfg: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_PATH.with_name("config.json.tmp")  # así nadie la lee a medio escribir
    tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, CONFIG_PATH)


def ensure_dirs(cfg: dict) -> None:
    for d in (DATA_DIR, SESSIONS_DIR, MODELS_DIR, Path(cfg["notes_dir"])):
        d.mkdir(parents=True, exist_ok=True)
    if not IS_WIN:  # grabaciones y apuntes: que no los lean otros usuarios del equipo
        DATA_DIR.chmod(0o700)


def get_logger(name: str) -> logging.Logger:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger("escriba")
    if not root.handlers:
        h = logging.FileHandler(LOG_PATH, encoding="utf-8")
        h.setFormatter(logging.Formatter("%(asctime)s [%(name)s] %(levelname)s %(message)s"))
        root.addHandler(h)
        root.setLevel(logging.INFO)
    return root.getChild(name)

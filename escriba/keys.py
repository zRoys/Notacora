"""Claves de los proveedores por internet. Aparte de config.json, que se puede compartir para pedir ayuda.

En Windows se cifran con DPAPI: solo las lee el mismo usuario en el mismo equipo.
En Linux, el archivo solo lo puede leer el usuario.
"""
from __future__ import annotations

import base64
import json
import os

from .config import DATA_DIR, IS_WIN, get_logger

log = get_logger("keys")
PATH = DATA_DIR / "keys.json"


def _dpapi(data: bytes, encrypt: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]

    crypt32, kernel32 = ctypes.WinDLL("crypt32", use_last_error=True), ctypes.WinDLL("kernel32")
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    fn = crypt32.CryptProtectData if encrypt else crypt32.CryptUnprotectData
    source, out = Blob(len(data), ctypes.create_string_buffer(data, len(data))), Blob()
    no_ui = 1
    if not fn(ctypes.byref(source), None, None, None, None, no_ui, ctypes.byref(out)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        kernel32.LocalFree(out.data)


def _load() -> dict:
    try:
        data = json.loads(PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        log.exception("No se pudieron leer las claves")
        return {}


def get(provider: str) -> str:
    stored = _load().get(provider)
    if not stored:
        return ""
    try:
        raw = base64.b64decode(stored)
        return (_dpapi(raw, False) if IS_WIN else raw).decode()
    except (OSError, ValueError):  # p. ej. datos copiados de otro equipo: habrá que escribirla de nuevo
        log.exception("No se pudo leer la clave de %s", provider)
        return ""


def put(provider: str, key: str) -> None:
    """Guarda la clave; vacía = la borra."""
    data = _load()
    data.pop(provider, None)
    if key:
        raw = key.encode()
        data[provider] = base64.b64encode(_dpapi(raw, True) if IS_WIN else raw).decode()
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = PATH.with_name("keys.json.tmp")
    tmp.unlink(missing_ok=True)
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, PATH)

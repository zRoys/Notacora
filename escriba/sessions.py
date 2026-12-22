"""Estado de cada grabación en disco, para no perder reuniones.

`meta.json` se escribe al empezar a grabar y pasa por: recording → pending → done.
Si la app se cierra de golpe o falla el procesamiento, el audio sigue en su
carpeta y se reintenta al volver a abrir Escriba (hasta MAX_ATTEMPTS veces).
"""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path

import psutil

from .config import SAMPLE_RATE

MAX_ATTEMPTS = 3
ID_FORMAT = "%Y%m%d-%H%M%S"  # nombre de la carpeta de cada sesión


def read_meta(session: Path) -> dict:
    try:
        meta = json.loads((session / "meta.json").read_text(encoding="utf-8"))
        return meta if isinstance(meta, dict) else {}
    except (OSError, ValueError):  # no existe o quedó a medio escribir
        return {}


def write_meta(session: Path, meta: dict) -> None:
    tmp = session / "meta.json.tmp"
    tmp.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, session / "meta.json")


def audio_seconds(session: Path) -> float:
    sizes = [p.stat().st_size for p in (session / "mic.pcm", session / "system.pcm") if p.exists()]
    return round(max(sizes, default=0) / 2 / SAMPLE_RATE, 1)  # int16 mono


def begin_processing(session: Path) -> dict:
    """Completa los datos que falten (grabación interrumpida) y cuenta el intento."""
    meta = read_meta(session)
    if "start" not in meta:
        try:
            start = dt.datetime.strptime(session.name, ID_FORMAT)
        except ValueError:
            start = dt.datetime.fromtimestamp(session.stat().st_mtime)
        meta["start"] = start.isoformat(timespec="seconds")
    meta.setdefault("app", "Recuperada")
    if meta.get("status") == "recording" or "duration" not in meta:
        meta["duration"] = audio_seconds(session)
    meta.update(status="pending", attempts=int(meta.get("attempts", 0)) + 1, worker_pid=os.getpid())
    write_meta(session, meta)
    return meta


def mark_done(session: Path) -> None:
    write_meta(session, {**read_meta(session), "status": "done"})


def _worker_alive(pid) -> bool:
    try:
        return bool(pid) and "escriba.worker" in psutil.Process(int(pid)).cmdline()
    except (psutil.Error, ValueError):
        return False


def pending(root: Path, keep_audio: bool) -> list[Path]:
    """Sesiones sin terminar, de la más antigua a la más reciente."""
    found = []
    for s in sorted(p for p in root.glob("*") if p.is_dir()):
        meta = read_meta(s)
        status = meta.get("status")
        if status == "done" or int(meta.get("attempts", 0)) >= MAX_ATTEMPTS:
            continue
        if meta and status is None and keep_audio:
            continue  # audio conservado por una versión anterior: ya tiene su nota
        if audio_seconds(s) > 0 and not _worker_alive(meta.get("worker_pid")):
            found.append(s)
    return found

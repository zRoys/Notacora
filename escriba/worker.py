"""Procesa una reunión grabada y termina (así el sistema recupera toda la memoria).

Uso: python -m escriba.worker <carpeta_de_sesion>
Escribe en stdout líneas JSON: {"progress": ...} y al final {"ok": ...}.
"""
from __future__ import annotations

import datetime as dt
import gc
import json
import shutil
import sys
import time
from pathlib import Path

from . import config, llm, notes, sessions
from .config import DATA_DIR, get_logger
from .transcribe import drop_echo, load_pcm, transcribe

log = get_logger("worker")


def emit(**msg) -> None:
    print(json.dumps(msg, ensure_ascii=False), flush=True)


def _is_memory_error(e: Exception) -> bool:
    text = str(e)
    if hasattr(e, "read"):
        try:
            text += e.read().decode("utf-8", "ignore")
        except Exception:  # noqa: BLE001
            pass
    return "memory" in text.lower()


def write_notes(cfg: dict, lines: list[str], lang: str, meta: dict) -> tuple[dict, dict]:
    lcfg = cfg["llm"]
    if lcfg.get("mode") == "none":
        return llm.empty_notes(), {}
    start = dt.datetime.fromisoformat(meta["start"])
    models = [lcfg["model"]] + ([lcfg["fallback_model"]] if lcfg.get("fallback_model") else [])
    server = llm.Ollama(lcfg)
    try:
        server.start()
        for i, model in enumerate(models):
            try:
                client = llm.Ollama({**lcfg, "model": model})
                result = llm.make_notes(client, lines, lang, cfg.get("user_name", ""),
                                        f"{start:%Y-%m-%d %H:%M}", meta["duration"], int(lcfg["num_ctx"]))
                result[1]["model"] = model
                return result
            except Exception as e:  # noqa: BLE001
                if i + 1 < len(models) and _is_memory_error(e):
                    log.warning("Sin memoria para %s; usando el modelo de respaldo %s", model, models[i + 1])
                    continue
                raise
    except Exception:  # noqa: BLE001  la transcripción se guarda aunque falle el LLM
        log.exception("No se pudieron generar las notas; se guarda solo la transcripción")
    finally:
        server.stop()
    return llm.empty_notes(), {}


def _finish(session: Path, cfg: dict) -> None:
    """Marca la sesión como terminada (para no reprocesarla) y borra el audio si no se conserva."""
    sessions.mark_done(session)
    if not cfg.get("keep_audio"):
        shutil.rmtree(session, ignore_errors=True)


def process(session: Path) -> dict:
    cfg = config.load()
    meta = sessions.begin_processing(session)
    if meta["duration"] < cfg["min_meeting_seconds"]:
        shutil.rmtree(session, ignore_errors=True)
        return {"ok": False, "discarded": True, "reason": "Reunión muy corta; descartada"}

    emit(progress="transcribe", pct=0)
    tracks = [("others", load_pcm(session / "system.pcm")), ("me", load_pcm(session / "mic.pcm"))]
    segments, lang, wmetrics = transcribe(tracks, cfg["whisper"],
                                          progress=lambda pct: emit(progress="transcribe", pct=pct))
    del tracks
    gc.collect()
    lang = lang or cfg["whisper"].get("language") or "en"
    me, others = llm._labels(lang, cfg.get("user_name", ""))
    for s in segments:
        s["who"] = me if s["who"] == "me" else others
    segments = drop_echo(segments, me, others)
    log.info("Transcripción: %d segmentos, idioma %s, %s", len(segments), lang, wmetrics)
    if not segments:
        _finish(session, cfg)
        return {"ok": False, "discarded": True, "reason": "No se detectó voz"}

    emit(progress="notes")
    lines = [f"[{notes.fmt_ts(s['start'])}] {s['who']}: {s['text']}" for s in segments]
    data, lmetrics = write_notes(cfg, lines, lang, meta)
    if not data["title"]:
        data["title"] = notes.fallback_title(segments, lang)

    fmt = cfg.get("format", "md")
    path = notes.save(notes.render(data, segments, meta, lang, fmt), data["title"], meta, Path(cfg["notes_dir"]), fmt)
    log.info("Guardado %s", path)
    with open(DATA_DIR / "metrics.jsonl", "a", encoding="utf-8") as f:  # para ajustar el perfil con datos reales
        f.write(json.dumps({"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "duration": meta["duration"],
                            "whisper": wmetrics, "llm": lmetrics}) + "\n")
    _finish(session, cfg)
    return {"ok": True, "path": str(path), "title": data["title"]}


def main() -> None:
    try:
        result = process(Path(sys.argv[1]))
    except Exception as e:  # noqa: BLE001
        log.exception("Error procesando %s", sys.argv[1:])
        result = {"ok": False, "reason": str(e)}
    emit(**result)


if __name__ == "__main__":
    main()

"""Procesa una reunión grabada y termina (así el sistema recupera toda la memoria).

Uso: python -m escriba.worker <carpeta_de_sesion>
     python -m escriba.worker --redo <nota> <plantilla>   (rehace el resumen de una nota guardada)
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

from . import config, library, llm, notes, sessions, templates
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
                                        f"{start:%Y-%m-%d %H:%M}", meta["duration"], int(lcfg["num_ctx"]),
                                        focus=templates.focus(meta.get("template")),
                                        user_notes=meta.get("user_notes", ""),
                                        progress=lambda i, n: emit(progress="notes", part=i, parts=n))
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
    meta["user_notes"] = sessions.user_notes(session)
    # Con notas escritas a mano nunca se descarta: sería perder trabajo del usuario.
    if meta["duration"] < cfg["min_meeting_seconds"] and not meta["user_notes"]:
        sessions.discard(session)
        return {"ok": False, "discarded": True, "reason": f"Muy corta: mínimo {cfg['min_meeting_seconds']} s"}

    emit(progress="transcribe", pct=0)
    tracks = [("others", load_pcm(session / "system.pcm")), ("me", load_pcm(session / "mic.pcm"))]
    segments, lang, wmetrics = transcribe(tracks, cfg["whisper"],
                                          progress=lambda pct: emit(progress="transcribe", pct=pct))
    del tracks
    gc.collect()
    lang = lang or cfg["whisper"].get("language") or "en"
    me, others = llm._labels(lang, cfg.get("user_name", ""))
    meta["me"] = me
    for s in segments:
        s["who"] = me if s["who"] == "me" else others
    segments = drop_echo(segments, me, others)
    log.info("Transcripción: %d segmentos, idioma %s, %s", len(segments), lang, wmetrics)
    if not segments and not meta["user_notes"]:
        _finish(session, cfg)
        return {"ok": False, "discarded": True, "reason": "No se detectó voz"}

    emit(progress="notes")
    lines = [f"[{notes.fmt_ts(s['start'])}] {s['who']}: {s['text']}" for s in segments]
    data, lmetrics = write_notes(cfg, lines, lang, meta) if lines else (llm.empty_notes(), {})
    no_summary = bool(lines) and not (data["summary"] or data["topics"])
    if not data["title"]:
        data["title"] = notes.fallback_title(segments, lang)

    fmt = cfg.get("format", "md")
    path = notes.save(notes.render(data, segments, meta, lang, fmt), data["title"], meta, Path(cfg["notes_dir"]), fmt)
    log.info("Guardado %s", path)
    try:
        with open(DATA_DIR / "metrics.jsonl", "a", encoding="utf-8") as f:  # para ajustar el perfil con datos reales
            f.write(json.dumps({"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "duration": meta["duration"],
                                "whisper": wmetrics, "llm": lmetrics}) + "\n")
    except OSError:  # la nota ya está guardada: fallar aquí la crearía otra vez al reintentar
        log.exception("No se pudieron guardar las métricas")
    _finish(session, cfg)
    return {"ok": True, "path": str(path), "title": data["title"], "no_summary": no_summary}


def redo(path: Path, template: str) -> dict:
    """Nuevo resumen a partir de la transcripción de una nota. Se guarda aparte: la original no se toca."""
    cfg = config.load()
    note = library.read(path)
    segments = library.segments(note.text) if note else []
    if not segments:
        return {"ok": False, "reason": "La nota no tiene transcripción"}
    if cfg["llm"].get("mode") == "none":
        return {"ok": False, "reason": "No hay modelo de notas instalado"}
    emit(progress="notes")
    meta = {**library.metadata(note), "template": template, "user_notes": library.user_notes(note.text)}
    lang = meta["lang"]
    who = {s["who"] for s in segments}
    default_me, _ = llm._labels(lang, "")
    name = meta.get("me") or (cfg.get("user_name") if cfg.get("user_name") in who else default_me)
    meta["me"] = name
    lines = [f"[{notes.fmt_ts(s['start'])}] {s['who']}: {s['text']}" for s in segments]
    data, metrics = write_notes({**cfg, "user_name": name}, lines, lang, meta)
    if not metrics or not (data["summary"] or data["topics"]):
        return {"ok": False, "reason": "No se pudo rehacer el resumen"}
    data["title"] = data["title"] or note.title
    fmt = "txt" if path.suffix == ".txt" else "md"
    out = notes.save(notes.render(data, segments, meta, lang, fmt), data["title"], meta, path.parent, fmt)
    return {"ok": True, "path": str(out), "title": data["title"]}


def main() -> None:
    try:
        if sys.argv[1] == "--redo":
            result = redo(Path(sys.argv[2]), sys.argv[3])
        else:
            result = process(Path(sys.argv[1]))
    except Exception as e:  # noqa: BLE001
        log.exception("Error procesando %s", sys.argv[1:])
        result = {"ok": False, "reason": str(e)}
    emit(**result)


if __name__ == "__main__":
    main()

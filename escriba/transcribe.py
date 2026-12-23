"""Transcripción local con faster-whisper (CPU o GPU NVIDIA) + limpieza."""
from __future__ import annotations

import ctypes
import difflib
import gc
import glob
import os
import re
import site
import time
from pathlib import Path

import numpy as np

from .config import IS_LINUX, IS_WIN, MODELS_DIR, SAMPLE_RATE, get_logger

log = get_logger("transcribe")


def prepare_cuda() -> None:
    """Las librerías CUDA vienen en paquetes pip `nvidia-*`; hay que darlas a conocer."""
    roots = [Path(p) for p in site.getsitepackages() + [site.getusersitepackages()]]
    if IS_WIN:
        for root in roots:
            for sub in ("nvidia/cublas/bin", "nvidia/cudnn/bin", "nvidia/cuda_nvrtc/bin"):
                p = root / sub
                if p.is_dir():
                    os.add_dll_directory(str(p))
                    os.environ["PATH"] = str(p) + os.pathsep + os.environ.get("PATH", "")
    elif IS_LINUX:
        # LD_LIBRARY_PATH ya no sirve con el proceso iniciado: precargamos las .so.
        for root in roots:
            for pattern in ("nvidia/cublas/lib/libcublasLt.so*", "nvidia/cublas/lib/libcublas.so*",
                            "nvidia/cudnn/lib/libcudnn*.so*"):
                for lib in sorted(glob.glob(str(root / pattern))):
                    try:
                        ctypes.CDLL(lib, mode=ctypes.RTLD_GLOBAL)
                    except OSError:
                        pass


CHUNK_SECONDS = 600


def _samples(path: Path) -> int:
    return path.stat().st_size // 2 if path.exists() else 0


def read_chunks(path: Path, seconds: float = CHUNK_SECONDS):
    """Lee la pista por partes (segundo inicial, audio): una hora entera ocuparía cientos de MB.
    Corta en el momento más silencioso del final de cada parte, para no partir palabras."""
    total, pos, size = _samples(path), 0, int(seconds * SAMPLE_RATE)
    while pos < total:
        pcm = np.fromfile(path, dtype="<i2", count=size, offset=pos * 2)
        if not pcm.size:
            return
        if pos + pcm.size < total:
            step = SAMPLE_RATE // 2
            tail = pcm[-min(30 * SAMPLE_RATE, pcm.size // 2):]
            blocks = tail[:tail.size // step * step].reshape(-1, step).astype(np.float32)
            if len(blocks):
                quiet = int(np.square(blocks).mean(axis=1).argmin())
                pcm = pcm[:pcm.size - tail.size + quiet * step + step // 2]
        yield pos / SAMPLE_RATE, pcm.astype(np.float32) / 32768.0
        pos += pcm.size


# Frases que Whisper inventa en silencios (aprendidas de subtítulos de internet).
_PHANTOMS = re.compile(
    r"^(¡?suscr[ií]bete!?|gracias por ver( el video)?|subt[ií]tulos (realizados|por).*|.*amara\.org.*"
    r"|thanks? for watching!?|thank you\.?|please subscribe.*|gracias\.?|música|\[música\]"
    r"|obrigado\.?|merci\.?|untertitel.*|sous-titres.*)$",
    re.IGNORECASE,
)


def looks_hallucinated(seg) -> bool:
    text = seg.text.strip()
    if _PHANTOMS.match(text.strip(" .¡!¿?")) or _PHANTOMS.match(text):
        return True
    if seg.no_speech_prob > 0.6 and seg.avg_logprob < -0.5:
        return True
    if seg.avg_logprob < -1.0 or seg.compression_ratio > 2.4:
        return True
    words = text.lower().replace(",", " ").replace(".", " ").split()
    return len(words) >= 3 and len(set(words)) == 1


def drop_echo(segments: list[dict], me: str, others: str) -> list[dict]:
    """Sin audífonos el micrófono capta a los demás: quita esos duplicados."""
    theirs = [s for s in segments if s["who"] == others]
    kept = [
        s for s in segments
        if not (s["who"] == me and any(
            abs(s["start"] - o["start"]) < 3.0
            and difflib.SequenceMatcher(None, s["text"].lower(), o["text"].lower()).ratio() > 0.6
            for o in theirs))
    ]
    return sorted(kept, key=lambda s: s["start"])


def load_model(wcfg: dict):
    if wcfg["device"] == "cuda":
        prepare_cuda()
    from faster_whisper import WhisperModel

    return WhisperModel(wcfg["model"], device=wcfg["device"], compute_type=wcfg["compute_type"],
                        cpu_threads=int(wcfg.get("cpu_threads") or 0), download_root=str(MODELS_DIR))


def transcribe(tracks: list[tuple[str, Path]], wcfg: dict, progress=None) -> tuple[list[dict], str | None, dict]:
    """tracks: [(hablante, archivo PCM)]. Devuelve (segmentos, idioma, métricas).
    Si la GPU falla, reintenta en CPU con el modelo `small`."""
    attempts = [wcfg]
    if wcfg["device"] != "cpu":
        attempts.append({**wcfg, "device": "cpu", "compute_type": "int8", "model": wcfg.get("cpu_fallback_model", "small"), "beam_size": 1})
    audio_s = sum(_samples(p) for _, p in tracks) / SAMPLE_RATE
    last = None
    for cfg in attempts:
        model = None
        try:
            t0 = time.time()
            model = load_model(cfg)
            out, lang, done = [], wcfg.get("language"), 0.0
            # Primero la pista con más audio: su idioma se fija para la otra.
            for who, path in sorted(tracks, key=lambda t: -_samples(t[1])):
                for at, audio in read_chunks(path):
                    if audio.size < SAMPLE_RATE or float(np.abs(audio).max()) < 1e-3:
                        continue
                    segs, info = model.transcribe(audio, language=lang, vad_filter=True,
                                                  beam_size=int(cfg.get("beam_size", 1)),
                                                  condition_on_previous_text=False)
                    kept = 0
                    for s in segs:
                        if s.text.strip() and not looks_hallucinated(s):
                            out.append({"start": at + s.start, "end": at + s.end, "who": who, "text": s.text.strip()})
                            kept += 1
                        if progress:
                            progress(min(99, int(100 * (done + at + s.end) / max(audio_s, 1))))
                    # Solo fija el idioma una parte con voz de verdad
                    if lang is None and kept and info.language_probability > 0.5:
                        lang = info.language
                done += _samples(path) / SAMPLE_RATE
            secs = time.time() - t0
            metrics = {"device": cfg["device"], "model": cfg["model"], "audio_s": round(audio_s, 1),
                       "whisper_s": round(secs, 1), "rtf": round(secs / max(audio_s, 1), 3)}
            return out, lang, metrics
        except Exception as e:  # noqa: BLE001
            last = e
            log.exception("Whisper falló con %s/%s", cfg["device"], cfg["model"])
        finally:
            del model
            gc.collect()
    raise RuntimeError(f"No se pudo transcribir: {last}")

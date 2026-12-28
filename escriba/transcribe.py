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


# Si el equipo no da abasto se sigue con un modelo más ligero, sin perder lo ya transcrito.
LIGHTER = {"large-v3-turbo": "small", "small": "base"}
SLOW_RTF = 0.25  # segundos de cómputo por segundo de audio: 1 h con las dos pistas llenas serían 30 min
TRIAL_SECONDS = 60  # cómputo mínimo antes de juzgar la velocidad


class _Transcriber:
    """Un modelo cargado que mide su velocidad y, en CPU, se cambia por otro más ligero si va muy lento."""

    def __init__(self, cfg: dict):
        self.cfg, self.model = cfg, load_model(cfg)
        self.can_step_down = cfg["device"] == "cpu"
        self._reset()

    def _reset(self) -> None:
        self.spent = self.covered = 0.0

    def _too_slow(self) -> bool:
        return (self.can_step_down and self.cfg["model"] in LIGHTER and self.spent >= TRIAL_SECONDS
                and self.spent > SLOW_RTF * self.covered)

    def _step_down(self) -> None:
        lighter = {**self.cfg, "model": LIGHTER[self.cfg["model"]]}
        log.warning("%s va muy lento (%.2f s por segundo de audio): se sigue con %s",
                    self.cfg["model"], self.spent / max(self.covered, 1), lighter["model"])
        self.model = None  # antes de cargar el otro: los dos a la vez podrían no caber
        gc.collect()
        try:
            self.model, self.cfg = load_model(lighter), lighter
        except Exception:  # noqa: BLE001  (sin descargar y sin internet)
            log.exception("No se pudo cargar %s; se sigue con %s", lighter["model"], self.cfg["model"])
            self.can_step_down = False
            self.model = load_model(self.cfg)
        self._reset()

    def segments(self, audio: np.ndarray, language: str | None):
        """Segmentos de `audio` con (inicio, fin, segmento, info)."""
        at = 0.0
        while True:
            t0, last = time.monotonic(), 0.0
            # temperature=0: por defecto Whisper repite hasta 6 veces cada tramo difícil (eco, ruido, voces encima).
            # Tarda varias veces más y casi siempre acaba en texto que `looks_hallucinated` descarta.
            segs, info = self.model.transcribe(audio[int(at * SAMPLE_RATE):], language=language, vad_filter=True,
                                               beam_size=int(self.cfg.get("beam_size", 1)), temperature=0.0,
                                               condition_on_previous_text=False)
            for s in segs:
                now = time.monotonic()
                self.spent += now - t0
                self.covered += max(0.0, s.end - last)
                t0, last = now, max(last, s.end)
                yield at + s.start, at + s.end, s, info
                if self._too_slow():
                    break
            else:
                return
            del segs
            self._step_down()
            at += last
            if audio.size - int(at * SAMPLE_RATE) < SAMPLE_RATE:
                return


def transcribe(tracks: list[tuple[str, Path]], wcfg: dict, progress=None) -> tuple[list[dict], str | None, dict]:
    """tracks: [(hablante, archivo PCM)]. Devuelve (segmentos, idioma, métricas).
    Si la GPU falla, reintenta en CPU con el modelo `small`."""
    attempts = [wcfg]
    if wcfg["device"] != "cpu":
        attempts.append({**wcfg, "device": "cpu", "compute_type": "int8", "model": wcfg.get("cpu_fallback_model", "small"), "beam_size": 1})
    audio_s = sum(_samples(p) for _, p in tracks) / SAMPLE_RATE
    last = None
    for cfg in attempts:
        whisper = None
        try:
            t0 = time.time()
            whisper = _Transcriber(cfg)
            out, lang, done = [], wcfg.get("language"), 0.0
            # Primero la pista con más audio: su idioma se fija para la otra.
            for who, path in sorted(tracks, key=lambda t: -_samples(t[1])):
                for at, audio in read_chunks(path):
                    if audio.size < SAMPLE_RATE or float(np.abs(audio).max()) < 1e-3:
                        continue
                    kept, info = 0, None
                    for start, end, s, info in whisper.segments(audio, lang):
                        if s.text.strip() and not looks_hallucinated(s):
                            out.append({"start": at + start, "end": at + end, "who": who, "text": s.text.strip()})
                            kept += 1
                        if progress:
                            progress(min(99, int(100 * (done + at + end) / max(audio_s, 1))))
                    # Solo fija el idioma una parte con voz de verdad
                    if lang is None and kept and info.language_probability > 0.5:
                        lang = info.language
                done += _samples(path) / SAMPLE_RATE
            secs = time.time() - t0
            metrics = {"device": cfg["device"], "model": whisper.cfg["model"], "audio_s": round(audio_s, 1),
                       "whisper_s": round(secs, 1), "rtf": round(secs / max(audio_s, 1), 3)}
            return out, lang, metrics
        except Exception as e:  # noqa: BLE001
            last = e
            log.exception("Whisper falló con %s/%s", cfg["device"], cfg["model"])
        finally:
            del whisper
            gc.collect()
    raise RuntimeError(f"No se pudo transcribir: {last}")

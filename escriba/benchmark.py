"""Mide la velocidad real del equipo (no solo sus especificaciones).

- Whisper: codifica 30 s de audio y obliga a decodificar 120 tokens (lo típico
  de 30 s de habla) suprimiendo el token de fin. No hace falta un audio de voz.
- LLM: lee la reunión de ejemplo y escribe ~150 tokens; Ollama devuelve las
  velocidades de lectura (prompt) y escritura (generación).
"""
from __future__ import annotations

import gc
import time
from pathlib import Path

import numpy as np

from .config import SAMPLE_RATE

FIXTURE = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "reunion_es.txt"
TOKENS_PER_30S = 120
TOKENS_PER_HOUR = 12600  # ~150 palabras/min × 60 × 1.4 tokens/palabra
# Real / sintético medido con voz real (scripts/bench_whisper.py, i5-11400F): el VAD,
# los cortes de segmento y el post-proceso hacen que lo real sea algo más lento.
CALIBRATION = {"base": 1.9, "small": 1.6, "large-v3-turbo": 1.3}


def whisper_rtf(wcfg: dict) -> float:
    """Segundos de cómputo por segundo de audio (0.1 = 10× más rápido que tiempo real)."""
    from faster_whisper.tokenizer import Tokenizer

    from .transcribe import load_model

    model = load_model(wcfg)
    try:
        audio = (np.random.RandomState(0).randn(30 * SAMPLE_RATE) * 0.05).astype(np.float32)
        feats = model.feature_extractor(audio)[:, :3000]
        if feats.shape[1] < 3000:
            feats = np.pad(feats, ((0, 0), (0, 3000 - feats.shape[1])))
        tok = Tokenizer(model.hf_tokenizer, model.model.is_multilingual, task="transcribe",
                        language="es" if model.model.is_multilingual else "en")
        prompt = list(tok.sot_sequence) + [tok.no_timestamps]

        def run(n_tokens: int) -> float:
            t0 = time.perf_counter()
            enc = model.encode(feats)
            model.model.generate(enc, [prompt], beam_size=int(wcfg.get("beam_size", 1)), max_length=n_tokens,
                                 suppress_tokens=[-1, tok.eot], suppress_blank=False)
            return time.perf_counter() - t0

        run(8)  # calentamiento
        return run(TOKENS_PER_30S) / 30.0 * CALIBRATION.get(wcfg["model"], 1.5)
    finally:
        del model
        gc.collect()


def llm_speed(lcfg: dict, model: str) -> tuple[float, float]:
    """(tokens/s de lectura, tokens/s de escritura)."""
    from .llm import Ollama

    text = FIXTURE.read_text(encoding="utf-8")
    client = Ollama({**lcfg, "model": model})
    ctx = int(lcfg.get("num_ctx", 8192))
    client.chat("Reply OK.", "OK", None, ctx, 1, keep_alive="2m")  # calentar: la 1.ª ejecución es mucho más lenta
    _, st = client.chat("Summarize the meeting in Spanish in a few bullet points.", text, None, ctx, 150)
    pp = st["prompt_eval_count"] / max(st["prompt_eval_duration"] / 1e9, 1e-6)
    tg = st["eval_count"] / max(st["eval_duration"] / 1e9, 1e-6)
    return pp, tg


def minutes_per_hour(rtf: float, pp_tps: float, tg_tps: float, num_ctx: int) -> float:
    whisper_min = rtf * 3600 / 60
    budget = max(num_ctx - 2200, 1000)
    chunks = max(1, -(-TOKENS_PER_HOUR // budget))
    gen_tokens = 900 + (chunks * 400 if chunks > 1 else 0)
    prompt_tokens = TOKENS_PER_HOUR * 1.15 + (chunks * 450 if chunks > 1 else 0)  # contextos largos van más lentos
    llm_min = (prompt_tokens / max(pp_tps, 0.1) + gen_tokens / max(tg_tps, 0.1) + 10 * (chunks + 1)) / 60
    return whisper_min + llm_min


def run(cfg: dict, prof) -> dict:
    rtf = whisper_rtf(cfg["whisper"])
    pp, tg = (0.0, 0.0)
    if cfg["llm"].get("mode") != "none":
        from .llm import Ollama

        with Ollama(cfg["llm"]):
            pp, tg = llm_speed({**cfg["llm"], "num_ctx": prof.num_ctx}, prof.llm_model)
    mph = minutes_per_hour(rtf, pp, tg, prof.num_ctx) if pp else rtf * 60
    return {"whisper_rtf": round(rtf, 3), "prompt_tps": round(pp, 1), "gen_tps": round(tg, 1),
            "minutes_per_hour": round(mph, 1)}

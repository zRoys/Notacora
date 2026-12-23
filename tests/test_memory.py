"""Notacora tiene que caber en equipos con poca memoria."""
import os
import subprocess
import sys
from types import SimpleNamespace

import numpy as np
import pytest

from escriba import transcribe as tr
from escriba import worker

SR = tr.SAMPLE_RATE


def test_numpy_does_not_reserve_threads():
    env = {k: v for k, v in os.environ.items() if k != "OPENBLAS_NUM_THREADS"}
    out = subprocess.run([sys.executable, "-c", "import escriba, os; print(os.environ['OPENBLAS_NUM_THREADS'])"],
                         env=env, capture_output=True, text=True)
    assert out.stdout.strip() == "1"


def test_chunks_lose_nothing_and_cut_in_silence(tmp_path):
    pcm = np.full(SR * 25, 8000, dtype="<i2")
    pcm[SR * 8:SR * 9] = 0  # la única pausa cerca del final de la primera parte
    pcm.tofile(tmp_path / "a.pcm")
    parts = list(tr.read_chunks(tmp_path / "a.pcm", seconds=10))
    assert 8 <= parts[1][0] <= 9
    assert np.array_equal(np.concatenate([a for _, a in parts]), pcm.astype(np.float32) / 32768)
    assert [at for at, _ in parts] == [sum(a.size for _, a in parts[:i]) / SR for i in range(len(parts))]
    assert list(tr.read_chunks(tmp_path / "nada.pcm")) == []


def test_times_continue_across_chunks(tmp_path, monkeypatch):
    np.full(SR * 25, 8000, dtype="<i2").tofile(tmp_path / "a.pcm")
    seg = dict(text="hola a todos", no_speech_prob=0, avg_logprob=0, compression_ratio=1)

    class Model:
        def transcribe(self, audio, **kw):
            return [SimpleNamespace(start=0.0, end=1.0, **seg)], SimpleNamespace(language="es", language_probability=0.9)

    monkeypatch.setattr(tr, "load_model", lambda cfg: Model())
    monkeypatch.setattr(tr.read_chunks, "__defaults__", (10,))
    segments, lang, _ = tr.transcribe([("me", tmp_path / "a.pcm"), ("others", tmp_path / "no.pcm")],
                                      {"device": "cpu", "model": "small"})
    starts = [s["start"] for s in segments]
    assert lang == "es" and len(starts) >= 3 and starts == sorted(starts) and starts[1] > 4


@pytest.mark.parametrize("free, expected", [(4.0, ["qwen3.5:2b", "qwen3.5:0.8b"]), (2.0, ["qwen3.5:0.8b"])])
def test_uses_the_model_that_fits(monkeypatch, free, expected):
    monkeypatch.setattr(worker, "free_gb", lambda: free)
    assert worker.models_that_fit(["qwen3.5:2b", "qwen3.5:0.8b"]) == expected


def test_backup_must_be_lighter_than_the_chosen_model(monkeypatch):
    monkeypatch.setattr(worker, "free_gb", lambda: 9)
    assert worker.models_that_fit(["qwen3.5:0.8b", "qwen3.5:0.8b"]) == ["qwen3.5:0.8b"]
    assert worker.models_that_fit(["mini", "qwen3.5:0.8b"], {"mini": 1.0}) == ["mini"]
    assert worker.models_that_fit(["grande", "qwen3.5:0.8b"]) == ["grande", "qwen3.5:0.8b"]


def test_waits_for_memory_and_then_goes_on(monkeypatch):
    free = iter([0.5, 0.5, 3.0])
    sent = []
    monkeypatch.setattr(worker, "free_gb", lambda: next(free))
    monkeypatch.setattr(worker.time, "sleep", lambda s: None)
    monkeypatch.setattr(worker, "emit", lambda **m: sent.append(m))
    assert worker.wait_for_memory(1.7)
    assert sent == [{"progress": "memory"}] * 2
    monkeypatch.setattr(worker, "free_gb", lambda: 0.5)
    assert not worker.wait_for_memory(1.7, minutes=0)

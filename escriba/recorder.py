"""Graba micrófono (tú) y audio del sistema (los demás) en dos archivos PCM
crudos de 16 kHz mono int16. Audio del sistema: loopback WASAPI en Windows,
"monitor" de la salida en Linux (PulseAudio/PipeWire).

Se usa PCM crudo (sin cabecera WAV) a propósito: si un hilo se queda bloqueado
o la app se cierra de golpe, el archivo sigue siendo legible.
"""
import ctypes
import math
import threading
import time
from pathlib import Path

import numpy as np
# Importar aquí (hilo principal): en Windows soundcard inicializa COM al
# importarse y falla si el hilo ya lo tenía inicializado.
import soundcard as sc

from .config import IS_LINUX, IS_WIN, SAMPLE_RATE, get_logger

log = get_logger("recorder")
CHUNK = SAMPLE_RATE // 10  # 100 ms
SILENCE = 1e-3  # por debajo de esto `transcribe` ignora la pista


class Clock:
    """Reloj compartido que descuenta las pausas, para que ambas pistas queden alineadas."""

    def __init__(self):
        self.t0 = time.monotonic()
        self.paused = False
        self.stopped = False
        self._paused_total = 0.0
        self._p0 = 0.0

    def pause(self):
        if not self.paused:
            self._p0 = time.monotonic()
            self.paused = True

    def resume(self):
        if self.paused:
            self._paused_total += time.monotonic() - self._p0
            self.paused = False

    def active_elapsed(self) -> float:
        now = self._p0 if self.paused else time.monotonic()
        return now - self.t0 - self._paused_total


class _TrackThread(threading.Thread):
    def __init__(self, label: str, path: Path, clock: Clock, loopback: bool):
        super().__init__(name=f"rec-{label}", daemon=True)
        self.label, self.path, self.clock, self.loopback = label, path, clock, loopback
        self.written = 0
        self.error = None
        self.heard = False  # ¿ha llegado algún sonido?
        self._peak, self._peak_at = 0.0, 0.0

    def level(self) -> float:
        """Volumen actual de 0 a 1 (escala en dB). El loopback calla del todo si no suena nada."""
        if self.clock.paused or self._peak <= 0 or time.monotonic() - self._peak_at > 0.5:
            return 0.0
        return min(1.0, max(0.0, 1 + 20 * math.log10(self._peak) / 60))

    def _device(self):
        if not self.loopback:
            return sc.default_microphone()
        spk = sc.default_speaker()
        if IS_LINUX:
            try:
                return sc.get_microphone(id=spk.id + ".monitor", include_loopback=True)
            except (IndexError, ValueError):
                pass
        return sc.get_microphone(id=str(spk.name), include_loopback=True)

    def run(self):
        if IS_WIN:
            ctypes.windll.ole32.CoInitializeEx(None, 0)  # COM para este hilo (MTA)
        try:
            dev = self._device()
            log.info("Pista %s -> %s", self.label, dev.name)
            with open(self.path, "ab") as f, dev.recorder(
                samplerate=SAMPLE_RATE, channels=1, blocksize=1024
            ) as rec:
                while not self.clock.stopped:
                    data = rec.record(numframes=CHUNK)
                    if self.clock.stopped:
                        break
                    if self.clock.paused or data is None or len(data) == 0:
                        continue
                    mono = data[:, 0] if data.ndim == 2 else data
                    self._peak, self._peak_at = float(np.abs(mono).max()), time.monotonic()
                    self.heard = self.heard or self._peak >= SILENCE
                    # El loopback no entrega datos mientras no suena nada:
                    # rellenamos con silencio para que la línea de tiempo cuadre.
                    expected = int(self.clock.active_elapsed() * SAMPLE_RATE)
                    gap = expected - len(mono) - self.written
                    if gap > SAMPLE_RATE // 4:
                        f.write(np.zeros(gap, dtype="<i2").tobytes())
                        self.written += gap
                    pcm = (np.clip(mono, -1.0, 1.0) * 32767).astype("<i2")
                    f.write(pcm.tobytes())
                    f.flush()
                    self.written += len(pcm)
        except Exception as e:  # noqa: BLE001
            self.error = e
            log.exception("Fallo en la pista %s", self.label)


class Recorder:
    def __init__(self, session_dir: Path):
        self.dir = session_dir
        self.clock = Clock()
        self.tracks = [
            _TrackThread("me", session_dir / "mic.pcm", self.clock, loopback=False),
            _TrackThread("others", session_dir / "system.pcm", self.clock, loopback=True),
        ]

    def start(self):
        for t in self.tracks:
            t.start()

    def pause(self):
        self.clock.pause()

    def resume(self):
        self.clock.resume()

    @property
    def paused(self) -> bool:
        return self.clock.paused

    def elapsed(self) -> float:
        return self.clock.active_elapsed()

    def stop(self) -> float:
        duration = self.clock.active_elapsed()
        self.clock.resume()
        self.clock.stopped = True
        for t in self.tracks:
            t.join(timeout=2.5)  # el loopback puede seguir bloqueado en silencio; no pasa nada
        return duration

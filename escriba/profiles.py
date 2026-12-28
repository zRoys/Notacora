"""Elige el perfil (modelos y ajustes) según el hardware.

Los modelos y velocidades de referencia salen de mediciones reales con
scripts/bench_llm.py y scripts/score_notes.py sobre las reuniones de prueba
(ver README, sección "Perfiles"). Referencia de CPU: Core i5-11400F, 6 núcleos.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

from .hardware import Hardware

REF_CORES = 6  # núcleos físicos del equipo donde se midieron las velocidades

# Tamaño de descarga (GB) y velocidad medida en CPU de referencia:
# pp = tokens/s leyendo el prompt, tg = tokens/s escribiendo.
LLM_CATALOG = {
    # modelo:       descarga,   lectura,   escritura,  puntaje de calidad (19 hechos, 2 reuniones)
    "qwen3.5:0.8b": {"gb": 1.3, "pp": 284.6, "tg": 42.1, "score": 12},
    "qwen3.5:2b": {"gb": 2.7, "pp": 133.6, "tg": 19.3, "score": 16},
    "gemma3:4b": {"gb": 3.3, "pp": 128.1, "tg": 13.4, "score": 19},
    "qwen3.5:4b": {"gb": 3.3, "pp": 110.1, "tg": 12.8, "score": 18},
    # En GPU (RTX 4070) se probaron también qwen3.5:9b (14/19) y gemma3:12b (13/19): no mejoraron a gemma3:4b (17-19/19).
}
# Segundos de cómputo por segundo de audio en CPU de referencia (int8, beam 1).
# Medido con voz real (3 min, TTS en español): error de palabras base 11.4 %, small 9.2 %, turbo 4.5 %.
WHISPER_CPU_RTF = {"base": 0.032, "small": 0.080, "large-v3-turbo": 0.215}
# RAM (GB) que ocupa el modelo de notas al escribir. Los qwen están medidos (8192 de contexto); los de 4b, estimados.
LLM_RAM_GB = {"qwen3.5:0.8b": 1.7, "qwen3.5:2b": 2.9, "gemma3:4b": 4.5, "qwen3.5:4b": 4.5}
WHISPER_RAM_GB = {"base": 0.6, "small": 1.0, "large-v3-turbo": 2.0}
WHISPER_GB = {"base": 0.15, "small": 0.5, "large-v3-turbo": 1.6}


@dataclass
class Profile:
    name: str
    label: str
    whisper: dict
    llm_model: str
    fallback_model: str
    num_ctx: int
    reasons: list[str] = field(default_factory=list)
    speed_factor: float = 1.0  # >1 = más rápido que el equipo de referencia
    gpu: bool = False

    @property
    def download_gb(self) -> float:
        gb = WHISPER_GB.get(self.whisper["model"], 1.0) + LLM_CATALOG.get(self.llm_model, {"gb": 3})["gb"]
        if self.fallback_model:
            gb += LLM_CATALOG.get(self.fallback_model, {"gb": 2})["gb"]
        return gb + (1.0 if self.gpu else 0.0)  # librerías CUDA


def _w(model: str, device: str = "cpu", compute: str = "int8", beam: int = 1, threads: int = 0) -> dict:
    return {"model": model, "device": device, "compute_type": compute, "beam_size": beam,
            "cpu_threads": threads, "cpu_fallback_model": "small"}


# De más ligero a más pesado. Cada uno: requisitos mínimos y modelos.
PROFILES = {
    "cpu-minimo": dict(label="CPU · equipos con poca RAM", ram=0, cores=1,
                       whisper=_w("base"), llm="qwen3.5:0.8b", fallback="", ctx=6144),
    "cpu-ligero": dict(label="CPU · 8 GB de RAM", ram=7.0, cores=2,
                       whisper=_w("small"), llm="qwen3.5:2b", fallback="qwen3.5:0.8b", ctx=8192),
    "cpu-equilibrado": dict(label="CPU · 12-16 GB de RAM", ram=11.0, cores=4,
                            whisper=_w("large-v3-turbo"), llm="gemma3:4b", fallback="qwen3.5:2b", ctx=12288),
    "gpu-basico": dict(label="GPU NVIDIA de 4-6 GB", gpu_vram=3.5,
                       whisper=_w("large-v3-turbo", "cuda", "int8_float16", 5), llm="gemma3:4b",
                       fallback="qwen3.5:2b", ctx=12288),
    "gpu": dict(label="GPU NVIDIA de 8 GB o más", gpu_vram=7.5,
                whisper=_w("large-v3-turbo", "cuda", "float16", 5), llm="gemma3:4b",
                fallback="qwen3.5:2b", ctx=16384),
}
CPU_ORDER = ["cpu-minimo", "cpu-ligero", "cpu-equilibrado"]
GPU_ORDER = ["gpu-basico", "gpu"]


def _speed_factor(hw: Hardware) -> float:
    f = min(hw.physical_cores, 12) / REF_CORES
    if hw.avx2 is False:
        f *= 0.4  # sin AVX2 la inferencia en CPU es mucho más lenta
    if hw.is_laptop:
        f *= 0.8  # límites de energía/temperatura de portátiles
    return round(max(f, 0.15), 2)


def _build(name: str, hw: Hardware, reasons: list[str]) -> Profile:
    p = PROFILES[name]
    threads = 0 if name.startswith("gpu") else min(hw.physical_cores, 8)
    whisper = {**p["whisper"], "cpu_threads": threads}
    # Los núcleos de un portátil engañan: muchos son de bajo consumo y todos bajan de velocidad al calentarse.
    if whisper["device"] == "cpu" and whisper["model"] == "large-v3-turbo" and (hw.is_laptop or _speed_factor(hw) < 0.9):
        whisper["model"] = "small"
        why = "Portátil sin GPU NVIDIA" if hw.is_laptop else "CPU con pocos núcleos"
        reasons = reasons + [f"{why}: Whisper small en vez de turbo (más rápido, algo menos preciso)"]
    return Profile(name=name, label=p["label"], whisper=whisper,
                   llm_model=p["llm"], fallback_model=p["fallback"], num_ctx=p["ctx"], reasons=reasons,
                   speed_factor=_speed_factor(hw), gpu=name.startswith("gpu"))


def choose(hw: Hardware, forced: str | None = None, cpu_only: bool = False) -> Profile:
    if cpu_only:
        hw = replace(hw, gpus=[])
        if forced and forced.startswith("gpu"):
            raise SystemExit("--cpu-only no se puede combinar con un perfil de GPU")
    if forced:
        if forced not in PROFILES:
            raise SystemExit(f"Perfil desconocido: {forced}. Opciones: {', '.join(PROFILES)}")
        return _build(forced, hw, ["perfil elegido manualmente"])

    reasons: list[str] = []
    nv = hw.best_nvidia
    if nv and (nv.compute_capability or 7.0) >= 6.1 and nv.vram_gb:
        for name in reversed(GPU_ORDER):
            if nv.vram_gb >= PROFILES[name]["gpu_vram"]:
                reasons.append(f"GPU {nv.name} con {nv.vram_gb} GB: Whisper y el LLM corren en la GPU")
                return _build(name, hw, reasons)
        reasons.append(f"La GPU {nv.name} tiene poca VRAM ({nv.vram_gb} GB): se usa la CPU")
    elif any(g.vendor == "amd" and not g.integrated for g in hw.gpus):
        reasons.append("GPU AMD: Whisper usa la CPU; Ollama puede aprovechar la GPU si es compatible")
    elif hw.gpus:
        reasons.append("Solo GPU integrada: todo corre en la CPU (es lo normal en equipos de oficina)")
    else:
        reasons.append("Sin GPU: todo corre en la CPU")

    chosen = "cpu-minimo"
    for name in CPU_ORDER:
        p = PROFILES[name]
        if hw.ram_gb >= p["ram"] and hw.physical_cores >= p["cores"]:
            chosen = name
    if hw.avx2 is False and chosen != "cpu-minimo":
        reasons.append("La CPU no tiene AVX2: se usa el perfil más ligero")
        chosen = "cpu-minimo"
    reasons.append(f"{hw.ram_gb} GB de RAM y {hw.physical_cores} núcleos → {PROFILES[chosen]['label']}")
    if hw.ram_available_gb < 3:
        reasons.append(f"Ahora solo hay {hw.ram_available_gb} GB libres: si falta memoria al procesar se usa el modelo de respaldo")
    return _build(chosen, hw, reasons)


def step_down(prof: Profile, hw: Hardware) -> Profile | None:
    order = GPU_ORDER if prof.gpu else CPU_ORDER
    i = order.index(prof.name)
    if i > 0:
        return _build(order[i - 1], hw, prof.reasons + ["bajado un nivel por velocidad medida"])
    if prof.gpu:  # de la GPU más básica a la CPU más capaz
        return replace(_build("cpu-equilibrado", hw, prof.reasons), reasons=prof.reasons + ["la GPU fue lenta"])
    return None


def estimate_minutes(prof: Profile, meeting_minutes: float) -> float:
    """Estimación antes de medir (el setup luego mide la velocidad real)."""
    from .benchmark import minutes_per_hour

    llm = LLM_CATALOG.get(prof.llm_model, {"pp": 100, "tg": 10})
    if prof.gpu:
        rtf, pp, tg = 0.03, 1500.0, 60.0
    else:
        f = prof.speed_factor
        rtf = (WHISPER_CPU_RTF.get(prof.whisper["model"]) or 0.25) / f
        pp, tg = (llm["pp"] or 100) * f, (llm["tg"] or 10) * f
    return minutes_per_hour(rtf, pp, tg, prof.num_ctx) * meeting_minutes / 60

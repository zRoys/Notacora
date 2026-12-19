"""Analiza el equipo: CPU, instrucciones AVX, RAM, GPU y disco. Sin dependencias
raras: psutil + lo que ofrece cada sistema operativo."""
from __future__ import annotations

import platform
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path

import psutil

from .config import DATA_DIR, IS_LINUX, IS_MAC, IS_WIN

NO_WINDOW = 0x08000000 if IS_WIN else 0


@dataclass
class GPU:
    name: str
    vendor: str  # nvidia | amd | intel | apple | other
    vram_gb: float | None = None
    compute_capability: float | None = None
    integrated: bool = False


@dataclass
class Hardware:
    os: str
    os_version: str
    arch: str
    cpu_name: str
    physical_cores: int
    logical_cores: int
    avx2: bool | None
    avx512: bool | None
    ram_gb: float
    ram_available_gb: float
    disk_free_gb: float
    gpus: list[GPU] = field(default_factory=list)
    is_wsl: bool = False
    is_laptop: bool | None = None

    @property
    def best_nvidia(self) -> GPU | None:
        nv = [g for g in self.gpus if g.vendor == "nvidia" and g.vram_gb]
        return max(nv, key=lambda g: g.vram_gb or 0) if nv else None

    def to_dict(self) -> dict:
        return asdict(self)


def _run(cmd: list[str], timeout: int = 15) -> str:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=NO_WINDOW)
        return r.stdout if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


# ---------------------------------------------------------------------- CPU ---
def _cpu_name() -> str:
    if IS_WIN:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
                return winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()
        except OSError:
            pass
    elif IS_LINUX:
        try:
            for line in Path("/proc/cpuinfo").read_text().splitlines():
                if line.lower().startswith("model name"):
                    return line.split(":", 1)[1].strip()
        except OSError:
            pass
    elif IS_MAC:
        name = _run(["sysctl", "-n", "machdep.cpu.brand_string"]).strip()
        if name:
            return name
    return platform.processor() or "desconocido"


def _cpu_flags() -> tuple[bool | None, bool | None]:
    if IS_WIN:
        try:
            import ctypes
            f = ctypes.windll.kernel32.IsProcessorFeaturePresent
            return bool(f(40)), bool(f(41))  # PF_AVX2_..., PF_AVX512F_...
        except Exception:  # noqa: BLE001
            return None, None
    if IS_LINUX:
        try:
            txt = Path("/proc/cpuinfo").read_text()
            flags = set(re.search(r"^flags\s*:(.*)$", txt, re.M).group(1).split())
            return "avx2" in flags, "avx512f" in flags
        except (OSError, AttributeError):
            return None, None
    if IS_MAC and platform.machine() == "arm64":
        return False, False  # Apple Silicon usa NEON, no AVX
    return None, None


# ---------------------------------------------------------------------- GPU ---
def _vendor(name: str) -> str:
    n = name.lower()
    if "nvidia" in n or "geforce" in n or "quadro" in n or "rtx" in n:
        return "nvidia"
    if "amd" in n or "radeon" in n:
        return "amd"
    if "intel" in n:
        return "intel"
    if "apple" in n:
        return "apple"
    return "other"


def _is_integrated(name: str, vendor: str) -> bool:
    n = name.lower()
    if vendor == "intel":
        return "arc" not in n or "arc(tm) graphics" in n  # Arc A-series es dedicada; "Arc Graphics" de Core Ultra es integrada
    if vendor == "amd":
        return bool(re.search(r"radeon(\(tm\))? (graphics|vega|\d{3}m)\b", n)) or "radeon graphics" in n
    return vendor == "apple"


def _nvidia_gpus() -> list[GPU]:
    exe = shutil.which("nvidia-smi")
    if not exe and IS_WIN:
        p = Path(r"C:\Windows\System32\nvidia-smi.exe")
        exe = str(p) if p.exists() else None
    if not exe:
        return []
    out = _run([exe, "--query-gpu=name,memory.total,compute_cap", "--format=csv,noheader,nounits"])
    if not out:
        out = _run([exe, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"])
    gpus = []
    for line in out.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        try:
            vram = round(float(parts[1]) / 1024, 1)
        except (IndexError, ValueError):
            vram = None
        try:
            cc = float(parts[2])
        except (IndexError, ValueError):
            cc = None
        gpus.append(GPU(parts[0], "nvidia", vram, cc, False))
    return gpus


def _other_gpus() -> list[GPU]:
    names: list[str] = []
    if IS_WIN:
        out = _run(["powershell", "-NoProfile", "-Command",
                    "(Get-CimInstance Win32_VideoController).Name"], timeout=20)
        names = [n.strip() for n in out.splitlines() if n.strip()]
    elif IS_LINUX:
        out = _run(["lspci"])
        names = [ln.split(": ", 1)[1] for ln in out.splitlines()
                 if re.search(r"VGA|3D controller|Display controller", ln) and ": " in ln]
    elif IS_MAC:
        out = _run(["system_profiler", "SPDisplaysDataType"], timeout=30)
        names = [ln.split(":", 1)[1].strip() for ln in out.splitlines() if "Chipset Model" in ln]
    skip = ("microsoft basic", "microsoft corporation", "hyper-v", "remote display", "virtual", "parsec", "meta virtual", "citrix")
    return [GPU(n, _vendor(n), None, None, _is_integrated(n, _vendor(n)))
            for n in names if not any(s in n.lower() for s in skip)]


def _gpus() -> list[GPU]:
    nv = _nvidia_gpus()
    others = [g for g in _other_gpus() if g.vendor != "nvidia" or not nv]
    return nv + others


def _is_laptop() -> bool | None:
    try:
        return psutil.sensors_battery() is not None
    except Exception:  # noqa: BLE001
        return None


def analyze() -> Hardware:
    vm = psutil.virtual_memory()
    anchor = DATA_DIR if DATA_DIR.exists() else Path.home()
    avx2, avx512 = _cpu_flags()
    return Hardware(
        os={"Darwin": "macOS"}.get(platform.system(), platform.system()),
        os_version=platform.version() if IS_WIN else platform.release(),
        arch=platform.machine(),
        cpu_name=_cpu_name(),
        physical_cores=psutil.cpu_count(logical=False) or 1,
        logical_cores=psutil.cpu_count(logical=True) or 1,
        avx2=avx2,
        avx512=avx512,
        ram_gb=round(vm.total / 1024**3, 1),
        ram_available_gb=round(vm.available / 1024**3, 1),
        disk_free_gb=round(shutil.disk_usage(anchor).free / 1024**3, 1),
        gpus=_gpus(),
        is_wsl=IS_LINUX and "microsoft" in platform.release().lower(),
        is_laptop=_is_laptop(),
    )

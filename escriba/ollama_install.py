"""Instala un Ollama *portátil* dentro de la carpeta de datos de Notacora.

Sin instalador, sin permisos de administrador y sin servicio en segundo plano:
Notacora lo enciende solo mientras procesa una reunión. Si el equipo ya tiene
Ollama instalado, se reutiliza ese y no se descarga nada.
"""
from __future__ import annotations

import hashlib
import json
import platform
import shutil
import subprocess
import tarfile
import urllib.request
import zipfile
from pathlib import Path

from .config import DATA_DIR, IS_LINUX, IS_WIN

try:  # verificar HTTPS con los certificados del sistema operativo (evita CERTIFICATE_VERIFY_FAILED)
    import truststore

    truststore.inject_into_ssl()
except ImportError:
    pass

OLLAMA_DIR = DATA_DIR / "ollama"
OLLAMA_MODELS_DIR = OLLAMA_DIR / "models"
PORTABLE_URL = "http://127.0.0.1:11435"  # puerto propio: no choca con un Ollama del sistema
LATEST = "https://github.com/ollama/ollama/releases/latest/download"
RELEASES_API = "https://api.github.com/repos/ollama/ollama/releases/latest"


def asset_name() -> str:
    arch = "arm64" if platform.machine().lower() in ("arm64", "aarch64") else "amd64"
    if IS_WIN:
        return f"ollama-windows-{arch}.zip"
    if IS_LINUX:
        return f"ollama-linux-{arch}.tar.zst"
    raise RuntimeError("Ollama portátil solo está soportado en Windows y Linux")


def binary_path() -> Path:
    return OLLAMA_DIR / ("ollama.exe" if IS_WIN else "bin/ollama")


def is_installed() -> bool:
    return binary_path().exists()


def _published_sha256(name: str) -> str:
    """La suma según el archivo que Ollama publica junto a cada versión."""
    req = urllib.request.Request(f"{LATEST}/sha256sum.txt", headers={"User-Agent": "escriba-installer"})
    with urllib.request.urlopen(req, timeout=20) as r:
        for line in r.read().decode().splitlines():
            digest, _, file = line.partition(" ")
            if file.strip().removeprefix("./") == name:
                return digest
    return ""


def _verify(path: Path, sha256: str) -> None:
    """Va a ejecutarse: si no es exactamente lo publicado, se borra y no se instala."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    if h.hexdigest() != sha256.lower():
        path.unlink()
        raise RuntimeError("La descarga de Ollama está dañada o no se pudo comprobar. Vuelve a intentarlo.")


def _release_asset(name: str) -> tuple[str, int, str, str]:
    """(dirección, tamaño, versión, SHA-256)"""
    try:
        req = urllib.request.Request(RELEASES_API, headers={"Accept": "application/vnd.github+json",
                                                            "User-Agent": "escriba-installer"})
        with urllib.request.urlopen(req, timeout=20) as r:
            rel = json.loads(r.read())
        for a in rel["assets"]:
            if a["name"] == name:
                sha = (a.get("digest") or "").removeprefix("sha256:") or _published_sha256(name)
                return a["browser_download_url"], int(a["size"]), rel["tag_name"], sha
    except Exception:  # noqa: BLE001
        pass
    return f"{LATEST}/{name}", 0, "latest", _published_sha256(name)


def _download(url: str, dest: Path, size: int, progress) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "escriba-installer"})
    with urllib.request.urlopen(req, timeout=60) as r, open(dest, "wb") as f:
        total = size or int(r.headers.get("Content-Length") or 0)
        done = 0
        while chunk := r.read(1 << 20):
            f.write(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)


def _extract(archive: Path, dest: Path) -> None:
    if archive.name.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            z.extractall(dest)
        return
    import zstandard  # solo Linux; se instala con requirements

    with open(archive, "rb") as fh, zstandard.ZstdDecompressor().stream_reader(fh) as zr, \
            tarfile.open(fileobj=zr, mode="r|") as tar:
        tar.extractall(dest, filter="data") if hasattr(tarfile, "data_filter") else tar.extractall(dest)


def _prune_gpu_libs(dest: Path) -> int:
    """En equipos sin GPU compatible, las librerías CUDA/ROCm sobran (más de 1 GB)."""
    freed = 0
    for d in (dest / "lib" / "ollama").glob("*"):
        if d.is_dir() and any(k in d.name.lower() for k in ("cuda", "rocm", "vulkan", "mlx")):
            freed += sum(f.stat().st_size for f in d.rglob("*") if f.is_file())
            shutil.rmtree(d, ignore_errors=True)
    return freed


def install(keep_gpu_libs: bool, progress=None, log=print) -> Path:
    name = asset_name()
    url, size, tag, sha = _release_asset(name)
    log(f"Descargando Ollama {tag} ({size / 1e6:.0f} MB)…" if size else f"Descargando Ollama ({name})…")
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    archive = DATA_DIR / name
    if not (archive.exists() and size and archive.stat().st_size == size):  # reutiliza una descarga completa
        part = DATA_DIR / (name + ".part")
        _download(url, part, size, progress)
        _verify(part, sha)
        part.replace(archive)
    else:
        _verify(archive, sha)
    log("Extrayendo…")
    tmp = DATA_DIR / "ollama.new"
    shutil.rmtree(tmp, ignore_errors=True)
    _extract(archive, tmp)
    if not keep_gpu_libs:
        freed = _prune_gpu_libs(tmp)
        if freed:
            log(f"Sin GPU compatible: se quitaron {freed / 1e9:.1f} GB de librerías de GPU")
    if OLLAMA_MODELS_DIR.exists():  # conservar modelos ya descargados al actualizar
        shutil.move(str(OLLAMA_MODELS_DIR), str(tmp / "models"))
    shutil.rmtree(OLLAMA_DIR, ignore_errors=True)
    tmp.rename(OLLAMA_DIR)
    archive.unlink(missing_ok=True)
    exe = binary_path()
    if not IS_WIN:
        exe.chmod(0o755)
    out = subprocess.run([str(exe), "--version"], capture_output=True, text=True, timeout=30)
    log((out.stdout or out.stderr).strip().splitlines()[-1] if (out.stdout or out.stderr) else "Ollama listo")
    return exe

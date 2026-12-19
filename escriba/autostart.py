"""Arrancar Escriba al iniciar sesión (Windows: carpeta Inicio; Linux: XDG autostart)."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from .config import IS_LINUX, IS_WIN

ROOT_DIR = Path(__file__).resolve().parents[1]


def _windowed_python() -> str:
    exe = Path(sys.executable)
    if IS_WIN:
        pyw = exe.with_name("pythonw.exe")
        return str(pyw if pyw.exists() else exe)
    return str(exe)


def _startup_dir() -> Path:
    if IS_WIN:
        return Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "autostart"


def entry_path() -> Path:
    return _startup_dir() / ("Escriba.lnk" if IS_WIN else "escriba.desktop")


def enable() -> Path:
    path = entry_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    py = _windowed_python()
    if IS_WIN:
        ps = (
            "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:ESC_LNK);"
            "$s.TargetPath=$env:ESC_PY;$s.Arguments='-m escriba run';"
            "$s.WorkingDirectory=$env:ESC_DIR;$s.Description='Escriba - notas de reuniones locales';$s.Save()"
        )
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True, capture_output=True,
                       env={**os.environ, "ESC_LNK": str(path), "ESC_PY": py, "ESC_DIR": str(ROOT_DIR)})
    elif IS_LINUX:
        path.write_text(
            "[Desktop Entry]\nType=Application\nName=Escriba\nComment=Notas de reuniones locales\n"
            f"Exec=sh -c 'cd \"{ROOT_DIR}\" && exec \"{py}\" -m escriba run'\n"
            "X-GNOME-Autostart-enabled=true\nTerminal=false\n",
            encoding="utf-8",
        )
    else:
        raise RuntimeError("Arranque automático no soportado en este sistema")
    return path


def disable() -> bool:
    path = entry_path()
    if path.exists():
        path.unlink()
        return True
    return False


def start_background() -> None:
    """Lanza la app residente sin ventana de consola."""
    py = _windowed_python()
    if IS_WIN:
        subprocess.Popen([py, "-m", "escriba", "run"], cwd=str(ROOT_DIR), creationflags=0x00000008 | 0x00000200)
    else:
        subprocess.Popen([py, "-m", "escriba", "run"], cwd=str(ROOT_DIR), start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)

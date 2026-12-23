"""Arrancar Notacora al iniciar sesión (Windows: carpeta Inicio; Linux: XDG autostart)."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from .config import IS_LINUX, IS_WIN, get_logger

log = get_logger("autostart")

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
    return _startup_dir() / ("Notacora.lnk" if IS_WIN else "escriba.desktop")


def menu_path() -> Path:
    """Acceso directo en el menú Inicio (Windows) o en el menú de aplicaciones (Linux)."""
    if IS_WIN:
        return _startup_dir().parent / "Notacora.lnk"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "applications" / "escriba.desktop"


def rename_old() -> None:
    """La app se llamaba Escriba: los accesos directos de entonces siguen sirviendo, con el nombre nuevo."""
    for path in (entry_path(), menu_path()) if IS_WIN else ():
        old = path.with_name("Escriba.lnk")
        try:
            if old.exists():
                old.unlink() if path.exists() else old.rename(path)
        except OSError as e:
            log.warning("No se pudo renombrar %s: %s", old, e)


def enable() -> Path:
    return _create(entry_path(), "run --background")


def add_to_menu() -> Path:
    return _create(menu_path(), "run")


def _create(path: Path, command: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    py = _windowed_python()
    if IS_WIN:
        ps = (
            "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:ESC_LNK);"
            "$s.TargetPath=$env:ESC_PY;$s.Arguments=$env:ESC_ARGS;"
            "$s.WorkingDirectory=$env:ESC_DIR;$s.IconLocation=$env:ESC_ICON;$s.Description='Notacora - notas de reuniones locales';$s.Save()"
        )
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True, capture_output=True,
                       env={**os.environ, "ESC_LNK": str(path), "ESC_PY": py, "ESC_DIR": str(ROOT_DIR),
                            "ESC_ICON": str(ROOT_DIR / "assets" / "escriba.ico"),
                            "ESC_ARGS": f"-m escriba {command}"})
    elif IS_LINUX:
        path.write_text(
            "[Desktop Entry]\nType=Application\nName=Notacora\nComment=Notas de reuniones locales\n"
            f"Exec=sh -c 'cd \"{ROOT_DIR}\" && exec \"{py}\" -m escriba {command}'\n"
            "X-GNOME-Autostart-enabled=true\nTerminal=false\n",
            encoding="utf-8",
        )
    else:
        raise RuntimeError("Arranque automático no soportado en este sistema")
    return path


def disable() -> bool:
    return _remove(entry_path())


def remove_from_menu() -> bool:
    return _remove(menu_path())


def _remove(path: Path) -> bool:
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

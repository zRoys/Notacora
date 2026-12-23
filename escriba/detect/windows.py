"""Windows: qué apps están usando el micrófono ahora mismo, con dos señales:

1. Motor de audio de Windows (IAudioSessionManager2 sobre el micrófono): procesos
   con una sesión de captura ACTIVA. Es la señal directa.
2. Registro de privacidad (ConsentStore\\microphone): LastUsedTimeStop == 0 indica
   "en uso". Cubre apps empaquetadas como el Teams nuevo (MSTeams_8wekyb3d8bbwe).
"""
import os
import sys
import winreg

# Orden obligatorio: soundcard inicializa COM al importarse y falla si ya estaba
# inicializado; comtypes sí tolera que ya lo esté (mismo modo MTA).
import soundcard  # noqa: E402,F401

sys.coinit_flags = 0  # MTA, igual que soundcard
import comtypes  # noqa: E402
import psutil  # noqa: E402
from pycaw.pycaw import AudioUtilities, IAudioSessionControl2, IAudioSessionManager2  # noqa: E402

from ..config import get_logger  # noqa: E402

log = get_logger("detector")
MIC_KEY = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"
_SESSION_ACTIVE = 1
_MY_PID = os.getpid()


def _subkeys(key):
    i = 0
    while True:
        try:
            yield winreg.EnumKey(key, i)
        except OSError:
            return
        i += 1


def _reg_in_use(key) -> bool:
    try:
        stop = winreg.QueryValueEx(key, "LastUsedTimeStop")[0]
        start = winreg.QueryValueEx(key, "LastUsedTimeStart")[0]
        return stop == 0 and start > 0
    except OSError:
        return False


def from_registry() -> list[str]:
    found = []
    try:
        root = winreg.OpenKey(winreg.HKEY_CURRENT_USER, MIC_KEY)
    except OSError:
        return found
    with root:
        for name in list(_subkeys(root)):
            try:
                with winreg.OpenKey(root, name) as k:
                    if name != "NonPackaged":
                        if _reg_in_use(k):
                            found.append(name)
                        continue
                    for sub in list(_subkeys(k)):  # apps clásicas: ruta con # en vez de \
                        with winreg.OpenKey(k, sub) as kk:
                            if _reg_in_use(kk):
                                found.append(sub.replace("#", "\\"))
            except OSError:
                continue
    return found


def from_audio_sessions() -> list[str]:
    found = []
    try:
        mic = AudioUtilities.GetMicrophone()
        if mic is None:
            return found
        # QueryInterface y no ctypes.cast: cast no suma una referencia, el objeto se libera dos veces y Windows
        # acaba cerrando la app de golpe, sin dejar nada en el registro.
        mgr = mic.Activate(IAudioSessionManager2._iid_, comtypes.CLSCTX_ALL, None).QueryInterface(IAudioSessionManager2)
        sessions = mgr.GetSessionEnumerator()
        for i in range(sessions.GetCount()):
            ctl = sessions.GetSession(i).QueryInterface(IAudioSessionControl2)
            if ctl.GetState() != _SESSION_ACTIVE:
                continue
            pid = ctl.GetProcessId()
            if not pid or pid == _MY_PID:  # ignorarnos a nosotros mismos
                continue
            try:
                found.append(psutil.Process(pid).exe())
            except psutil.Error:
                continue
    except Exception:  # noqa: BLE001  (sin micrófono, dispositivo desconectado, etc.)
        log.debug("Sesiones de audio no disponibles", exc_info=True)
    return found


def apps_using_mic() -> list[str]:
    return sorted(set(from_audio_sessions()) | set(from_registry()))

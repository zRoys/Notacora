"""Solo Windows: la consulta del micrófono se repite cada 1.5 s y no debe dañar la memoria del proceso."""
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.skipif(sys.platform != "win32", reason="usa el motor de audio de Windows")
def test_polling_the_microphone_does_not_crash():
    code = "from escriba.detect.windows import from_audio_sessions as f\nfor _ in range(1000): f()"
    r = subprocess.run([sys.executable, "-X", "faulthandler", "-c", code], cwd=Path(__file__).resolve().parents[1],
                       capture_output=True, text=True, errors="replace")
    assert r.returncode == 0, r.stderr

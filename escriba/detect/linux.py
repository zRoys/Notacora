"""Linux: flujos de captura activos en PulseAudio / PipeWire (vía `pactl`)."""
from __future__ import annotations

import os
import re
import shutil
import subprocess

_MY_PID = str(os.getpid())
_IGNORE = ("peak detect", "pavucontrol", "escriba")


def parse_source_outputs(text: str) -> list[dict]:
    """Convierte la salida de `pactl list source-outputs` en una lista de dicts."""
    items, cur = [], None
    for line in text.splitlines():
        if re.match(r"^\S.*#\d+\s*$", line):  # "Source Output #42"
            cur = {"corked": False, "props": {}}
            items.append(cur)
        elif cur is not None:
            s = line.strip()
            if s.lower().startswith("corked:"):
                cur["corked"] = s.split(":", 1)[1].strip().lower() in ("yes", "sí", "si")
            m = re.match(r'^([\w.]+) = "(.*)"$', s)
            if m:
                cur["props"][m.group(1)] = m.group(2)
    return items


def apps_using_mic() -> list[str]:
    if not shutil.which("pactl"):
        return []
    try:
        out = subprocess.run(["pactl", "list", "source-outputs"], capture_output=True, text=True,
                             timeout=5, env={**os.environ, "LC_ALL": "C"}).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    found = []
    for so in parse_source_outputs(out):
        p = so["props"]
        if so["corked"] or p.get("application.process.id") == _MY_PID:
            continue
        label = " ".join(filter(None, [p.get("application.process.binary"), p.get("application.name")]))
        if label and not any(x in (label + " " + p.get("media.name", "")).lower() for x in _IGNORE):
            found.append(label)
    return found

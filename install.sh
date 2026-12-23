#!/usr/bin/env bash
# Instalador de Notacora para Linux.
# Uso:  ./install.sh          (argumentos extra se pasan al lanzador, p. ej. ./install.sh -y)
set -euo pipefail
cd "$(dirname "$0")"

echo "Notacora · instalador para Linux"

if grep -qi microsoft /proc/version 2>/dev/null; then
  echo "Estás en WSL: desde aquí no se puede grabar el audio de Windows."
  echo "Ejecuta install.ps1 desde PowerShell en Windows."
  exit 1
fi

PY=""
for c in python3.12 python3.11 python3.13 python3.10 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if (3,10) <= sys.version_info[:2] <= (3,13) else 1)'; then
    PY="$(command -v "$c")"; break
  fi
done

# Paquetes del sistema necesarios: venv, tkinter (píldora), pactl (detección) y libpulse (audio).
missing=()
[ -n "$PY" ] || missing+=(python)
[ -n "$PY" ] && ! "$PY" -c 'import venv, ensurepip' 2>/dev/null && missing+=(venv)
[ -n "$PY" ] && ! "$PY" -c 'import tkinter' 2>/dev/null && missing+=(tk)
command -v pactl >/dev/null 2>&1 || missing+=(pactl)
ldconfig -p 2>/dev/null | grep -q 'libpulse.so.0' || missing+=(libpulse)

if [ ${#missing[@]} -gt 0 ]; then
  if command -v apt-get >/dev/null; then
    pkgs="python3 python3-venv python3-tk pulseaudio-utils libpulse0"; cmd="sudo apt-get install -y $pkgs"
  elif command -v dnf >/dev/null; then
    pkgs="python3 python3-tkinter pulseaudio-utils pulseaudio-libs"; cmd="sudo dnf install -y $pkgs"
  elif command -v pacman >/dev/null; then
    pkgs="python tk libpulse"; cmd="sudo pacman -S --needed $pkgs"
  elif command -v zypper >/dev/null; then
    pkgs="python3 python3-tk pulseaudio-utils libpulse0"; cmd="sudo zypper install -y $pkgs"
  else
    echo "Faltan: ${missing[*]}. Instálalos con el gestor de paquetes de tu distribución."; exit 1
  fi
  echo "Faltan paquetes del sistema (${missing[*]})."
  read -r -p "¿Ejecutar ahora: $cmd ? [S/n] " r
  if [[ -z "$r" || "$r" =~ ^[sSyY] ]]; then $cmd; else echo "Instálalos y vuelve a ejecutar."; exit 1; fi
  for c in python3.12 python3.11 python3.13 python3.10 python3; do
    command -v "$c" >/dev/null 2>&1 && PY="$(command -v "$c")" && break
  done
fi

echo "Python: $PY"
[ -x .venv/bin/python ] || "$PY" -m venv .venv
echo "Instalando dependencias de Python…"
.venv/bin/python -m pip install -q --disable-pip-version-check --upgrade pip
.venv/bin/python -m pip install -q --disable-pip-version-check -r requirements.txt
exec .venv/bin/python -m escriba setup "$@"

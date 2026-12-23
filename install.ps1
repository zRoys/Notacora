# Instalador de Notacora para Windows.
# Uso (PowerShell, dentro de la carpeta del proyecto):
#   powershell -ExecutionPolicy Bypass -File .\install.ps1
# Argumentos extra se pasan al lanzador, p. ej.:  .\install.ps1 -y   o   .\install.ps1 --profile cpu-ligero
$ErrorActionPreference = "Stop"
$Dir = $PSScriptRoot
Set-Location $Dir

function Find-Python {
    foreach ($v in "3.12", "3.11", "3.13", "3.10") {
        try {
            $exe = & py "-$v" -c "import sys; print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $exe) { return $exe.Trim() }
        } catch {}
    }
    foreach ($cmd in "python", "python3") {
        $p = Get-Command $cmd -ErrorAction SilentlyContinue
        if ($p -and $p.Source -notlike "*WindowsApps*") {
            $ok = & $p.Source -c "import sys; print(int((3,10) <= sys.version_info[:2] <= (3,13)))" 2>$null
            if ($ok -eq "1") { return $p.Source }
        }
    }
    return $null
}

Write-Host "Notacora · instalador para Windows" -ForegroundColor Cyan
$Py = Find-Python
if (-not $Py) {
    Write-Host "No se encontró Python 3.10-3.13." -ForegroundColor Yellow
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        $r = Read-Host "¿Instalar Python 3.12 para tu usuario con winget? [S/n]"
        if ($r -eq "" -or $r -match "^[sSyY]") {
            winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
            $env:Path = [Environment]::GetEnvironmentVariable("Path", "User") + ";" + $env:Path
            $Py = Find-Python
        }
    }
    if (-not $Py) { throw "Instala Python 3.12 desde https://www.python.org/downloads/ (marca 'tcl/tk') y vuelve a ejecutar." }
}
Write-Host "Python: $Py"

& $Py -c "import tkinter" 2>$null
if ($LASTEXITCODE -ne 0) { throw "Tu Python no incluye tkinter. Reinstálalo marcando la opción 'tcl/tk and IDLE'." }

$Venv = Join-Path $Dir ".venv"
$VPy = Join-Path $Venv "Scripts\python.exe"
if (-not (Test-Path $VPy)) {
    Write-Host "Creando entorno virtual…"
    & $Py -m venv $Venv
}
Write-Host "Instalando dependencias de Python…"
& $VPy -m pip install -q --disable-pip-version-check --upgrade pip
& $VPy -m pip install -q --disable-pip-version-check -r (Join-Path $Dir "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "Falló la instalación de dependencias." }

$env:PYTHONIOENCODING = "utf-8"
& $VPy -m escriba setup @args
exit $LASTEXITCODE

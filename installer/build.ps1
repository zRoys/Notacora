# Crea NotacoraSetup.exe: la app con su propio Python y sus dependencias, sin tocar el Python del equipo.
# Necesita Inno Setup 6 (https://jrsoftware.org/isinfo.php). Uso:  .\installer\build.ps1
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$Root = Split-Path $PSScriptRoot
$Build = Join-Path $Root "build"
$App = Join-Path $Build "app"

# Python portátil con tkinter. Al actualizarlo, cambia también la suma.
$PyUrl = "https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.12.16%2B20261215-x86_64-pc-windows-msvc-install_only_stripped.tar.gz"
$PySha = "51ce1061f62891598a63d3adefd55d4e6381ac82f2d2dbc7fe352511789831da"

function Check($what) { if ($LASTEXITCODE -ne 0) { throw "Falló: $what" } }

if (Test-Path $Build) { Remove-Item $Build -Recurse -Force }
New-Item $App -ItemType Directory | Out-Null
$Archive = Join-Path $Build "python.tar.gz"
Invoke-WebRequest $PyUrl -OutFile $Archive
if ((Get-FileHash $Archive -Algorithm SHA256).Hash -ne $PySha) { throw "La descarga de Python no coincide con su suma." }
& "$env:SystemRoot\System32\tar.exe" -xzf $Archive -C $App
Check "extraer Python"

$Py = Join-Path $App "python\python.exe"
& $Py -m pip install -q --disable-pip-version-check -r (Join-Path $Root "requirements.txt")
Check "instalar dependencias"

Copy-Item (Join-Path $Root "escriba"), (Join-Path $Root "assets") $App -Recurse
Copy-Item (Join-Path $Root "requirements-cuda.txt"), (Join-Path $Root "LICENSE"), (Join-Path $PSScriptRoot "configurar.cmd") $App
Get-ChildItem $App -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force

$Version = & $Py -c "import sys; sys.dont_write_bytecode = True; sys.path.insert(0, sys.argv[1]); import escriba; print(escriba.__version__)" $App
Check "leer la versión"
$Iscc = @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe") |
    Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $Iscc) { throw "No se encontró Inno Setup 6." }
& $Iscc /Q "/DVersion=$Version" (Join-Path $PSScriptRoot "escriba.iss")
Check "crear el instalador"
Get-Item (Join-Path $Build "NotacoraSetup.exe") | Select-Object FullName, Length

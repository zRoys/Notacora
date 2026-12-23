# Prueba el instalador de verdad en un equipo de usar y tirar (CI): instala, abre, actualiza y desinstala.
$ErrorActionPreference = "Stop"
$Root = Split-Path $PSScriptRoot
$Setup = Join-Path $Root "build\NotacoraSetup.exe"
$App = "$env:LOCALAPPDATA\Programs\Escriba"
$Py = "$App\python\python.exe"

if (-not $env:CI) { throw "Solo para CI: desinstalaría tu Escriba." }

function Silent($exe) {
    $p = Start-Process $exe "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART" -Wait -PassThru
    return $p.ExitCode
}
function Assert($ok, $what) { if (-not $ok) { throw "FALLO: $what" }; Write-Host "ok  $what" }
function Listening { [bool](Get-NetTCPConnection -LocalPort 47391 -State Listen -ErrorAction SilentlyContinue) }

Assert ((Silent $Setup) -eq 0) "se instala"
Assert (Test-Path "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Notacora.lnk") "acceso directo en el menú Inicio"

# Los tests, con el Python y el código instalados (no los del repositorio)
$Tmp = Join-Path $env:RUNNER_TEMP "prueba"
New-Item $Tmp -ItemType Directory | Out-Null
Copy-Item "$Root\tests" $Tmp -Recurse
& $Py -m pip install -q --disable-pip-version-check --target "$Tmp\lib" pytest
$env:PYTHONPATH = "$App;$Tmp\lib"
Push-Location $Tmp
& $Py -c "import escriba, sys; print(escriba.__file__); sys.exit(not escriba.__file__.lower().startswith(sys.argv[1].lower()))" $App
Assert ($LASTEXITCODE -eq 0) "se prueba el código instalado"
& $Py -m pytest -q tests
Assert ($LASTEXITCODE -eq 0) "pasan los tests"
Pop-Location
$env:PYTHONPATH = ""

function Open-Escriba {
    Start-Process "$App\python\pythonw.exe" "-m", "escriba", "run" -WorkingDirectory $App
    foreach ($i in 1..40) { if (Listening) { break }; Start-Sleep -Milliseconds 500 }
    Start-Sleep 4
    Assert (Listening) "Escriba se abre"
    $log = Get-Content "$env:LOCALAPPDATA\Escriba\escriba.log" -Raw
    Assert ($log -notmatch "ERROR|Traceback") "sin errores en el registro"
}
Open-Escriba
Assert ((Silent $Setup) -eq 0) "se actualiza con la app abierta"
Assert (-not (Listening)) "la actualización cerró la app"
Open-Escriba
Assert ((Silent "$App\unins000.exe") -eq 0) "se desinstala"
foreach ($i in 1..20) { if (-not (Test-Path $App)) { break }; Start-Sleep 1 }
Assert (-not (Test-Path $App)) "no deja archivos"
Assert (Test-Path "$env:LOCALAPPDATA\Escriba") "conserva los datos si no se pide borrarlos"

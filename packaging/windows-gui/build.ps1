# Construye el instalador de Freefall para Windows: dist\Freefall-Setup-<versión>-x64.exe
#
# Requisitos (una vez):
#   - Python 3.12 o 3.13 de python.org (incluye tkinter)
#   - Inno Setup 6:  winget install JRSoftware.InnoSetup
#
# Uso, desde la raíz del repositorio:
#   powershell -ExecutionPolicy Bypass -File packaging\windows-gui\build.ps1
#   powershell -ExecutionPolicy Bypass -File packaging\windows-gui\build.ps1 -NoLocalSpeech   # sin voz offline (~150 MB menos)

param(
    [string]$Python = "py -3.12",
    [switch]$NoLocalSpeech
)

$ErrorActionPreference = "Stop"
$Root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
Set-Location $Root

$version = (Select-String -Path pyproject.toml -Pattern '^version\s*=\s*"([^"]+)"').Matches[0].Groups[1].Value
Write-Host "Freefall $version"

# 1. Entorno de construcción aislado
if (Test-Path .build-venv) { Remove-Item -Recurse -Force .build-venv }
Invoke-Expression "$Python -m venv .build-venv"
$py = Join-Path $Root ".build-venv\Scripts\python.exe"
& $py -c "import tkinter, sys; print('tkinter', tkinter.TkVersion, 'python', sys.version)"
if ($LASTEXITCODE -ne 0) { throw "Este Python no tiene tkinter. Instala Python desde python.org." }

& $py -m pip install --disable-pip-version-check --upgrade pip
$extras = if ($NoLocalSpeech) { "voice" } else { "voice,local-stt" }
& $py -m pip install --disable-pip-version-check ".[$extras]" "pyinstaller>=6.10,<8"
if ($LASTEXITCODE -ne 0) { throw "pip install falló" }

# 2. Programas (dist\Freefall\Freefall.exe y freefall-cli.exe)
if (Test-Path dist\Freefall) { Remove-Item -Recurse -Force dist\Freefall }
& $py -m PyInstaller --noconfirm --distpath dist --workpath build\pyinstaller packaging\windows-gui\freefall-gui.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller falló" }

# 3. Comprobación rápida del trabajador congelado
& dist\Freefall\freefall-cli.exe --version
if ($LASTEXITCODE -ne 0) { throw "freefall-cli.exe no arranca" }
$wav = Join-Path $env:TEMP "freefall-check.wav"
& $py -c "import wave; w=wave.open(r'$wav','wb'); w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(b'\x00\x10'*16000); w.close()"
$out = & dist\Freefall\freefall-cli.exe --worker transcribe --stt "fake:hola" --stt-language es $wav
Write-Host $out
if (-not ($out -match '"transcript"')) { throw "el trabajador no devolvió la transcripción" }
& dist\Freefall\freefall-cli.exe speech-model status

# 4. Instalador
$iscc = @(
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "No se encontró Inno Setup 6 (winget install JRSoftware.InnoSetup)" }
& $iscc "/DAppVersion=$version" packaging\windows-gui\freefall.iss
if ($LASTEXITCODE -ne 0) { throw "Inno Setup falló" }

Get-ChildItem dist\Freefall-Setup-*.exe | ForEach-Object {
    $hash = (Get-FileHash $_.FullName -Algorithm SHA256).Hash
    Write-Host "Listo: $($_.FullName)  SHA256 $hash"
}

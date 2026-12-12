# Gera o instalador do Windows: dist\diffmit-<versão>-setup.exe
# e também uma versão portátil: dist\diffmit-<versão>-windows-portable.zip
#
# Requisitos (na máquina Windows que vai compilar):
#   - Python 3.9+  (https://www.python.org/downloads/ ou: winget install Python.Python.3.12)
#   - Inno Setup 6 (https://jrsoftware.org/isdl.php  ou: winget install JRSoftware.InnoSetup)
# Uso: clique duas vezes em build.bat, ou rode no PowerShell:
#   powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1
$ErrorActionPreference = "Stop"
$Root = (Resolve-Path "$PSScriptRoot\..\..").Path
Set-Location $Root

$Version = (Select-String -Path "$Root\diffmit.py" -Pattern '^__version__ = "(.+)"').Matches[0].Groups[1].Value
Write-Host "== diffmit $Version ==" -ForegroundColor Cyan

# 1. ambiente Python isolado com PyQt6 + PyInstaller
$Venv = "$Root\build\venv-win"
if (-not (Test-Path "$Venv\Scripts\python.exe")) {
    if (Get-Command py -ErrorAction SilentlyContinue) { & py -3 -m venv $Venv } else { & python -m venv $Venv }
    if ($LASTEXITCODE -ne 0) { throw "Falha ao criar o ambiente virtual. O Python está instalado?" }
}
$Py = "$Venv\Scripts\python.exe"
& $Py -m pip install --upgrade pip
& $Py -m pip install -r "$Root\packaging\windows\requirements.txt"
if ($LASTEXITCODE -ne 0) { throw "Falha ao instalar as dependências." }

# 2. executável (pasta com diffmit.exe + bibliotecas)
$Work = "$Root\build\pyinstaller"
& $Py -m PyInstaller --noconfirm --clean --windowed `
    --name diffmit `
    --icon "$Root\assets\diffmit.ico" `
    --add-data "$Root\assets\diffmit.png;assets" `
    --collect-submodules pygments.lexers `
    --distpath "$Work\dist" --workpath "$Work\work" --specpath $Work `
    "$Root\diffmit.py"
if ($LASTEXITCODE -ne 0) { throw "Falha no PyInstaller." }

New-Item -ItemType Directory -Force -Path "$Root\dist" | Out-Null

# 3. versão portátil (.zip)
$Zip = "$Root\dist\diffmit-$Version-windows-portable.zip"
if (Test-Path $Zip) { Remove-Item $Zip }
Compress-Archive -Path "$Work\dist\diffmit" -DestinationPath $Zip
Write-Host "Portátil: $Zip" -ForegroundColor Green

# 4. instalador (Inno Setup)
$Iscc = @(
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
) | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if (-not $Iscc) { $Iscc = (Get-Command iscc -ErrorAction SilentlyContinue).Source }
if (-not $Iscc) {
    Write-Warning "Inno Setup 6 não encontrado; o instalador .exe não foi gerado. Instale com: winget install JRSoftware.InnoSetup"
    exit 0
}
& $Iscc "/DAppVersion=$Version" "$Root\packaging\windows\diffmit.iss"
if ($LASTEXITCODE -ne 0) { throw "Falha no Inno Setup." }
Write-Host "Instalador: $Root\dist\diffmit-$Version-setup.exe" -ForegroundColor Green

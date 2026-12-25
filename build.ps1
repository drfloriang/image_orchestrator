# Builds dist\ImageOrchestrator.exe. Needs Python 3.11 or newer on the PATH.
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$python = '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { python -m venv .venv }
& $python -m pip install --quiet --disable-pip-version-check pillow pi-heif pyinstaller pytest
if ($LASTEXITCODE) { throw 'Installing the dependencies failed.' }
# --copy-metadata puts the licence texts of the bundled libraries into the executable.
& $python -m PyInstaller --noconfirm --clean --onefile --windowed --name ImageOrchestrator `
    --log-level WARN --specpath build --paths . `
    --copy-metadata pillow --copy-metadata pi_heif `
    image_orchestrator\__main__.py
if ($LASTEXITCODE) { throw 'The build failed.' }
Write-Host "Created $PSScriptRoot\dist\ImageOrchestrator.exe"

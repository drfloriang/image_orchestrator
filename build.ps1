# Builds dist\ImageOrchestrator.exe. Needs Python 3.11 or newer on the PATH.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'  # the progress bar slows downloads down a lot
Set-Location $PSScriptRoot
$python = '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { python -m venv .venv }
& $python -m pip install --quiet --disable-pip-version-check pillow pi-heif pyinstaller pytest
if ($LASTEXITCODE) { throw 'Installing the dependencies failed.' }

# FFmpeg, LGPL build without the GPL encoders. Month-end builds stay available for about two years.
$ffmpegUrl = 'https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases/download/autobuild-2026-11-30-12-45/ffmpeg-n9.1-7-gb19b76de55-win64-lgpl-shared-9.1.zip'
$ffmpegHash = '6a8af335105d39a89a4314b03d913e5e2d37a54301ba3c88e9d4a02b04fdced7'
$ffmpeg = 'vendor\ffmpeg'
$stamp = "$ffmpeg\SHA256.txt"
if (-not (Test-Path $stamp) -or (Get-Content $stamp) -ne $ffmpegHash) {
    Write-Host 'Downloading FFmpeg (83 MB) ...'
    New-Item -ItemType Directory -Force build, $ffmpeg | Out-Null
    Invoke-WebRequest $ffmpegUrl -OutFile build\ffmpeg.zip -UseBasicParsing
    if ((Get-FileHash build\ffmpeg.zip -Algorithm SHA256).Hash -ne $ffmpegHash) { throw 'The FFmpeg download is damaged.' }
    if (Test-Path build\ffmpeg) { Remove-Item -Recurse -Force build\ffmpeg }
    Expand-Archive build\ffmpeg.zip build\ffmpeg
    Remove-Item "$ffmpeg\*.dll", "$ffmpeg\*.exe"
    Copy-Item build\ffmpeg\*\bin\*.dll, build\ffmpeg\*\bin\ffmpeg.exe, build\ffmpeg\*\bin\ffprobe.exe $ffmpeg
    Copy-Item build\ffmpeg\*\LICENSE.txt "$ffmpeg\FFmpeg-LICENSE.txt"
    Set-Content $stamp $ffmpegHash
    Remove-Item -Recurse -Force build\ffmpeg, build\ffmpeg.zip
}

# --copy-metadata puts the licence texts of the bundled libraries into the executable.
# FFmpeg goes to the top level, because PyInstaller would add its libraries there a second time anyway.
& $python -m PyInstaller --noconfirm --clean --onefile --windowed --name ImageOrchestrator `
    --log-level WARN --specpath build --paths . `
    --copy-metadata pillow --copy-metadata pi_heif --add-data "$PSScriptRoot\vendor\ffmpeg;." `
    image_orchestrator\__main__.py
if ($LASTEXITCODE) { throw 'The build failed.' }
Write-Host "Created $PSScriptRoot\dist\ImageOrchestrator.exe"

# Builds dist\Card Print Studio\Card Print Studio.exe, then runs the packaged GUI self test.
$ErrorActionPreference = "Continue"
Set-Location $PSScriptRoot
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    py -3 -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r requirements.txt
}
$python = ".\.venv\Scripts\python.exe"
& $python tools\make_icon.py
if ($LASTEXITCODE) { throw "Icon generation failed" }

& $python -m PyInstaller --noconfirm --clean --windowed --name "Card Print Studio" `
    --icon "$PSScriptRoot\assets\icon.ico" `
    --add-data "$PSScriptRoot\assets\icon.ico;assets" `
    --add-data "$PSScriptRoot\assets\fonts;assets/fonts" `
    --exclude-module tkinter --exclude-module pytest --exclude-module fitz --exclude-module pymupdf `
    --exclude-module PySide6.QtQml --exclude-module PySide6.QtQuick --exclude-module PySide6.QtNetwork `
    --exclude-module PySide6.QtWebEngineCore --exclude-module PySide6.QtPdf `
    --specpath build run.py
if ($LASTEXITCODE) { throw "PyInstaller failed" }

$out = "dist\Card Print Studio"
Remove-Item "$out\_internal\cv2\opencv_videoio_ffmpeg*.dll", "$out\_internal\PySide6\opengl32sw.dll" -ErrorAction SilentlyContinue
Copy-Item README.md, THIRD_PARTY_LICENSES.md $out -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force "$out\docs", "$out\samples" | Out-Null
Copy-Item docs\*.md "$out\docs" -ErrorAction SilentlyContinue
Copy-Item -Recurse -Force samples\* "$out\samples" -ErrorAction SilentlyContinue
Write-Output "Built $PSScriptRoot\$out\Card Print Studio.exe"

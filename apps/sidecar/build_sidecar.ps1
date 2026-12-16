# Builds apps/sidecar/dist/supercheat-sidecar/ (one-folder PyInstaller bundle) for electron-builder.
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$py = if (Test-Path .venv\Scripts\python.exe) { '.venv\Scripts\python.exe' } else { 'python' }
& $py -m pip install --quiet pyinstaller
& $py -m PyInstaller --noconfirm --clean --name supercheat-sidecar --console `
  --collect-all faster_whisper --collect-all ctranslate2 --collect-data tokenizers `
  --collect-submodules uvicorn --collect-submodules app `
  --exclude-module pytest --exclude-module tkinter `
  run_sidecar.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }
Write-Host "OK -> $PSScriptRoot\dist\supercheat-sidecar"

# Plain copies of the Whisper models the app uses by default (small = finals, base = live preview),
# shipped with the installer so the first meeting needs no download.
$env:SUPERCHEAT_MODELS_DIR = "$PSScriptRoot\models"
& $py -c "from app.stt.engine import get_engine; get_engine('small'); get_engine('base')"
$out = "$PSScriptRoot\dist\models"
foreach ($size in 'small', 'base') {
  $snap = Get-ChildItem "$PSScriptRoot\models\models--Systran--faster-whisper-$size\snapshots" | Select-Object -First 1
  New-Item -ItemType Directory -Force "$out\faster-whisper-$size" | Out-Null
  foreach ($f in 'config.json', 'model.bin', 'tokenizer.json', 'vocabulary.txt') {
    Copy-Item (Get-Item "$($snap.FullName)\$f").FullName "$out\faster-whisper-$size\$f" -Force
  }
}
Write-Host "OK -> $out"

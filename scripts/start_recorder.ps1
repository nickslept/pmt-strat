# Start the live recorder and restart it if it exits unexpectedly.
# Run from the repo folder in PowerShell:
#   powershell -ExecutionPolicy Bypass -File scripts\start_recorder.ps1
# Extra arguments are passed to record_live.py (e.g. --root data\raw_check --duration-s 300).
# Stop with Ctrl+C (press it once; if the window still shows "restarting", press it again).

$ErrorActionPreference = "Continue"
Set-Location (Split-Path -Parent $PSScriptRoot)

$uv = $null
$cmd = Get-Command uv -ErrorAction SilentlyContinue
if ($cmd) { $uv = $cmd.Source }
if (-not $uv) { $uv = "C:\Users\nslep\AppData\Roaming\Python\Python314\Scripts\uv.exe" }
if (-not (Test-Path $uv)) {
    Write-Host "uv not found (looked on PATH and at $uv). Install it with: python -m pip install --user uv"
    exit 1
}

Write-Host "pmedge live recorder - repo $(Get-Location) - uv $uv"
Write-Host "Status lines appear every 60 s. Log: data\logs\recorder.log. Ctrl+C to stop."

$restarts = 0
while ($true) {
    & $uv run python scripts/record_live.py @args
    $code = $LASTEXITCODE
    if ($code -eq 0) { Write-Host "recorder stopped normally."; break }
    if ($code -eq 3) { Write-Host "another recorder is already running; not starting a second one."; break }
    $restarts += 1
    $stamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    Write-Host "$stamp recorder exited with code $code (restart #$restarts); restarting in 10 s. Ctrl+C to stop."
    Start-Sleep -Seconds 10
}

# One-time local setup on Windows (PowerShell), run from the repository root:
#   powershell -ExecutionPolicy Bypass -File deployment\setup_windows.ps1
$ErrorActionPreference = "Stop"
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
if (-not (Test-Path ".env")) { Copy-Item "deployment\.env.example" ".env" }
Write-Host ""
Write-Host "Setup complete. Start the app with:"
Write-Host "  cd src; ..\.venv\Scripts\python.exe serve.py"
Write-Host "Then open http://127.0.0.1:5000 and register the first account (it becomes the administrator)."

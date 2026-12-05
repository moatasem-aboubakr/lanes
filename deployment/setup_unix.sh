#!/usr/bin/env sh
# One-time local setup on macOS / Linux, run from the repository root:
#   sh deployment/setup_unix.sh
set -e
python3 -m venv .venv
. .venv/bin/activate
pip install --upgrade pip
pip install -r requirements-dev.txt
[ -f .env ] || cp deployment/.env.example .env
echo ""
echo "Setup complete. Start the app with:"
echo "  . .venv/bin/activate && cd src && python serve.py"
echo "Then open http://127.0.0.1:5000 and register the first account (it becomes the administrator)."

#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
FRONTEND_DIR="$ROOT_DIR/frontend"

echo "==> Video Cleaner setup"

if ! command -v ffmpeg >/dev/null 2>&1; then
  echo ""
  echo "!! FFmpeg is not installed."
  echo "   Install it with: brew install ffmpeg"
  echo ""
else
  echo "==> Found ffmpeg: $(command -v ffmpeg)"
fi

PYTHON_BIN="python3.12"
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "python3.12 not found, falling back to python3"
  PYTHON_BIN="python3"
fi

echo "==> Creating Python virtualenv (backend/venv)"
if [ ! -d "$BACKEND_DIR/venv" ]; then
  "$PYTHON_BIN" -m venv "$BACKEND_DIR/venv"
fi

echo "==> Installing Python dependencies (this can take a while — installs PyTorch)"
"$BACKEND_DIR/venv/bin/pip" install --upgrade pip
"$BACKEND_DIR/venv/bin/pip" install -r "$BACKEND_DIR/requirements.txt"

echo "==> Installing frontend dependencies"
(cd "$FRONTEND_DIR" && npm install)

echo "==> Creating data directories"
mkdir -p "$ROOT_DIR/data/projects" "$ROOT_DIR/data/exports"

echo ""
echo "Setup complete."
if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "Remember to install ffmpeg before running: brew install ffmpeg"
fi
echo "Start the app with: ./scripts/start.sh"
echo ""
echo "Optional: for more precise word timing (tighter cuts), install Montreal Forced"
echo "Aligner with: ./scripts/setup_mfa.sh   (uses conda, ~2 GB)"

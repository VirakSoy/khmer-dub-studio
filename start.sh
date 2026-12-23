#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -d ".venv" ]; then
  echo "Creating Python virtual environment..."
  python3 -m venv .venv
  .venv/bin/pip install --upgrade pip
  .venv/bin/pip install -r requirements.txt
fi

if command -v node >/dev/null 2>&1; then
  if [ ! -d "node_modules" ]; then
    echo "Installing Electron dependencies..."
    npm install
  fi
  echo "Launching KhmerDub Studio Desktop App..."
  npm start
else
  echo "Node.js not found. Starting local studio server at http://127.0.0.1:8765"
  .venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8765
fi

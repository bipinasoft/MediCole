#!/usr/bin/env bash
# MediCole – start backend (port 8000, auto-reload) and frontend (port 5173) on macOS / Linux.
set -e
cd "$(dirname "$0")"
command -v python3 >/dev/null || { echo "Python 3.10+ is required"; exit 1; }
command -v npm >/dev/null || { echo "Node.js 18+ is required"; exit 1; }

echo "=== Preparing backend ==="
[ -d backend/.venv ] || python3 -m venv backend/.venv
backend/.venv/bin/python -m pip install --disable-pip-version-check -q -r backend/requirements.txt
[ -f backend/.env ] || cp backend/.env.example backend/.env
(cd backend && .venv/bin/python -m app.seed_demo)

echo "=== Preparing frontend ==="
(cd frontend && [ -d node_modules ] || npm install --no-audit --no-fund)

(cd backend && .venv/bin/python run_server.py 8000 --reload) &
BACK=$!
trap 'kill $BACK 2>/dev/null' EXIT
echo "Backend running (pid $BACK). Opening frontend at http://localhost:5173"
cd frontend && npm run dev

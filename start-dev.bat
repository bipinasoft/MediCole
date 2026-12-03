@echo off
title RN Medical Store - Setup
REM Starts the backend (port 8000, auto-reload) and the React UI (port 5173), then opens the browser.
cd /d %~dp0

where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Python is not installed or not in PATH. Install Python 3.10+ from https://www.python.org/downloads/ ^(tick "Add to PATH"^).
  pause & exit /b 1
)
where npm >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Node.js is not installed or not in PATH. Install Node.js 18+ from https://nodejs.org/
  pause & exit /b 1
)

echo === Preparing backend (first time takes a few minutes) ===
if not exist backend\.venv\Scripts\python.exe python -m venv backend\.venv
backend\.venv\Scripts\python -m pip install --disable-pip-version-check -q -r backend\requirements.txt
if errorlevel 1 ( echo [ERROR] Could not install backend packages. & pause & exit /b 1 )
if not exist backend\.env copy backend\.env.example backend\.env >nul
pushd backend
.venv\Scripts\python -m app.seed_demo
popd

echo === Preparing frontend ===
pushd frontend
if not exist node_modules call npm install --no-audit --no-fund
if errorlevel 1 ( echo [ERROR] npm install failed. & popd & pause & exit /b 1 )
popd

start "RN backend (keep open)" cmd /k "cd /d %~dp0backend && .venv\Scripts\python run_server.py 8000 --reload"
start "RN frontend (keep open)" cmd /k "cd /d %~dp0frontend && npm run dev"
echo Waiting for servers to start...
timeout /t 8 >nul
start http://localhost:5173
echo.
echo RN Medical Store is running at http://localhost:5173
echo On a phone in the same Wi-Fi: http://^<this-computer-IP^>:5173
echo Login: superadmin / Admin@123   or   owner1 / Demo@123
echo Close the two server windows to stop.
pause

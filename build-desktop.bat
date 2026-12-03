@echo off
REM Builds the Windows installer: release\RN Medical Store Setup x.y.z.exe
REM Needs: Node.js 18+ and Python 3.10+ installed on this Windows PC.
setlocal
cd /d %~dp0

echo === 1/3 Building React UI ===
cd frontend
call npm install || goto :err
call npm run build || goto :err
cd ..

echo === 2/3 Packaging FastAPI server (PyInstaller) ===
cd backend
if not exist .venv python -m venv .venv
call .venv\Scripts\pip install -r requirements.txt pyinstaller || goto :err
call .venv\Scripts\pyinstaller --noconfirm --onedir --name rnmedical-server ^
  --collect-submodules app --collect-submodules uvicorn --hidden-import sqlalchemy.dialects.sqlite ^
  run_server.py || goto :err
cd ..

echo === 3/3 Building desktop installer (Electron) ===
cd desktop
call npm install || goto :err
call npm run dist || goto :err
cd ..
echo.
echo DONE. Installer is in desktop\release\
goto :eof

:err
echo BUILD FAILED. See messages above.
exit /b 1

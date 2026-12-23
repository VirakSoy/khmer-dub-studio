@echo off
setlocal
cd /d "%~dp0"

echo === KhmerDub Studio Launcher ===

set "PY_CMD=python"
where python >nul 2>nul
if %ERRORLEVEL% NEQ 0 (
  where py >nul 2>nul
  if %ERRORLEVEL% EQU 0 (
    set "PY_CMD=py -3"
  ) else (
    echo [ERROR] Python 3 not found on PATH. Install Python 3.10+ and check "Add Python to PATH".
    pause
    exit /b 1
  )
)

if not exist ".venv\Scripts\python.exe" (
  echo Creating Python virtual environment...
  %PY_CMD% -m venv .venv
  if %ERRORLEVEL% NEQ 0 (
    echo [ERROR] Failed to create .venv.
    pause
    exit /b 1
  )
  .venv\Scripts\python -m pip install --upgrade pip
  .venv\Scripts\pip install -r requirements.txt
  if %ERRORLEVEL% NEQ 0 (
    echo [ERROR] Failed to install Python dependencies.
    pause
    exit /b 1
  )
)

where node >nul 2>nul
if %ERRORLEVEL% EQU 0 (
  if not exist "node_modules" (
    echo Installing Electron dependencies...
    call npm install
  )
  echo Launching KhmerDub Studio Desktop App...
  call npm start
  if %ERRORLEVEL% NEQ 0 (
    echo [WARN] Electron exited with an error. Falling back to browser mode...
    start "" "http://127.0.0.1:8765"
    .venv\Scripts\python -m uvicorn backend.main:app --host 127.0.0.1 --port 8765
  )
) else (
  echo Node.js not found. Launching backend + browser mode...
  echo Open http://127.0.0.1:8765 in Chrome/Edge if it does not open automatically.
  start "" "http://127.0.0.1:8765"
  .venv\Scripts\python -m uvicorn backend.main:app --host 127.0.0.1 --port 8765
)

if %ERRORLEVEL% NEQ 0 pause

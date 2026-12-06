@echo off
REM Starts JARVIS. Double-click this file. First time: it creates the virtual environment and installs everything.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
    echo Setting up JARVIS for the first time...
    python -m venv .venv || goto :error
    .venv\Scripts\python.exe -m pip install --upgrade pip
    .venv\Scripts\python.exe -m pip install -r requirements.txt || goto :error
)
if not exist .env copy .env.example .env >nul
.venv\Scripts\python.exe main.py
if errorlevel 1 goto :error
exit /b 0
:error
echo.
echo Something went wrong. Scroll up and read the first red error line.
pause

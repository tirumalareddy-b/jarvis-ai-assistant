@echo off
REM Starts the JARVIS REST API. Then open http://127.0.0.1:8000/docs in your browser.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
    echo Run start_jarvis.bat once first so the virtual environment is created.
    pause
    exit /b 1
)
.venv\Scripts\python.exe -m pip install -r requirements.txt --quiet
.venv\Scripts\python.exe main.py --api
pause

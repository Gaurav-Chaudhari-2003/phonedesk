@echo off
cd /d "%~dp0"
if not exist .venv (
  echo First run: setting up...
  python -m venv .venv || (echo Python not found. Install it from python.org and tick "Add to PATH". & pause & exit /b)
)
fc /b requirements.txt .venv\requirements.txt >nul 2>&1 || (
  .venv\Scripts\pip install -r requirements.txt && copy /y requirements.txt .venv\requirements.txt >nul
)
.venv\Scripts\python server.py %*
pause

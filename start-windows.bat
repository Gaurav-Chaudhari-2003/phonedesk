@echo off
rem PhoneDesk for Windows. Double-click it once: it installs what is missing (Python, and cloudflared
rem for the any-network link), sets everything up, can start PhoneDesk after every login, and shows the
rem link and QR code for your phone. Later it just starts PhoneDesk / shows the link again.
setlocal EnableDelayedExpansion
cd /d "%~dp0"
set "PATH=%~dp0tools;%PATH%"

if exist .venv\Scripts\python.exe goto ready

echo.
echo === PhoneDesk setup ===
set "PY="
for %%P in (py python) do if not defined PY (
  %%P -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set "PY=%%P"
)
if not defined PY (
  echo Python 3.10 or newer is missing.
  where winget >nul 2>&1 || (echo Install it from https://www.python.org/downloads/ - tick "Add python.exe to PATH" - and start this again. & pause & exit /b 1)
  choice /m "Install Python now with winget"
  if errorlevel 2 (pause & exit /b 1)
  winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements || (pause & exit /b 1)
  echo Python is installed. Close this window and double-click start-windows.bat again.
  pause & exit /b 0
)
%PY% -m venv .venv || (echo Could not make the Python environment. & pause & exit /b 1)
if not exist .env copy /y .env.example .env >nul

echo.
echo Use PhoneDesk from anywhere (mobile data, any Wi-Fi)? You get an https link for every network.
choice /m "Turn it on"
if errorlevel 2 (
  powershell -NoProfile -Command "(gc .env) -replace '^PHONEDESK_REMOTE=.*','PHONEDESK_REMOTE=false' | sc .env"
) else (
  powershell -NoProfile -Command "(gc .env) -replace '^PHONEDESK_REMOTE=.*','PHONEDESK_REMOTE=true' | sc .env"
  where cloudflared >nul 2>&1 || where tailscale >nul 2>&1 || (
    where winget >nul 2>&1 && winget install -e --id Cloudflare.cloudflared --accept-source-agreements --accept-package-agreements
  )
)

echo.
choice /m "Start PhoneDesk by itself after every login"
if not errorlevel 2 (
  powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Startup')+'\PhoneDesk.lnk'); $s.TargetPath='%~dp0.venv\Scripts\pythonw.exe'; $s.Arguments='server.py'; $s.WorkingDirectory='%~dp0'; $s.Save()"
  echo PhoneDesk will start by itself after every login.
)

:ready
fc /b requirements.txt .venv\requirements.txt >nul 2>&1 || (
  .venv\Scripts\python -m pip install -q --disable-pip-version-check -r requirements.txt && copy /y requirements.txt .venv\requirements.txt >nul
)
.venv\Scripts\python server.py %*
pause

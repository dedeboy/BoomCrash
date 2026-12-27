@echo off
cd /d "%~dp0"
if exist "%~dp0BoomCrash.exe" (
  start "" "%~dp0BoomCrash.exe"
  exit /b 0
)
where py >nul 2>nul && (py -3 "%~dp0..\..\pc\boomcrash_desktop.py" & exit /b 0)
python "%~dp0..\..\pc\boomcrash_desktop.py"

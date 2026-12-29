@echo off
setlocal
cd /d "%~dp0"

echo ============================================
echo   BoomCrash - PC installation
echo ============================================

where py >nul 2>nul
if %errorlevel%==0 (
  set "PY=py -3"
) else (
  where python >nul 2>nul
  if %errorlevel%==0 (
    set "PY=python"
  ) else (
    echo Python 3 was not found.
    echo Install it from https://www.python.org/downloads/ and re-run install.bat
    echo (tick "Add python.exe to PATH" in the installer).
    pause
    exit /b 1
  )
)

echo.
echo Installing BoomCrash (this PC, current user)...
%PY% -m pip install --upgrade pip >nul 2>nul
%PY% -m pip install --user "%~dp0..\.." || goto :pipfallback

:installed
set "HERE=%CD%"
if not exist "%~dp0..\..\config" mkdir "%~dp0..\..\config"

echo Creating shortcuts...
powershell -NoProfile -Command "$w=New-Object -ComObject WScript.Shell; $s=$w.CreateShortcut([Environment]::GetFolderPath('Desktop')+'\BoomCrash.lnk'); if (Test-Path '%HERE%\BoomCrash.exe') { $s.TargetPath='%HERE%\BoomCrash.exe' } else { $s.TargetPath='cmd.exe'; $s.Arguments='/c start \"\" pythonw \"%HERE%\..\..\pc\boomcrash_desktop.py\"' }; $s.WorkingDirectory='%HERE%'; $s.Save()"
powershell -NoProfile -Command "$w=New-Object -ComObject WScript.Shell; $s=$w.CreateShortcut([Environment]::GetFolderPath('StartMenu')+'\BoomCrash.lnk'); if (Test-Path '%HERE%\BoomCrash.exe') { $s.TargetPath='%HERE%\BoomCrash.exe' } else { $s.TargetPath='cmd.exe'; $s.Arguments='/c start \"\" pythonw \"%HERE%\..\..\pc\boomcrash_desktop.py\"' }; $s.WorkingDirectory='%HERE%'; $s.Save()"

echo.
echo ============================================
echo   Installed. Open "BoomCrash" from the
echo   Desktop or Start menu.
echo   1. EA setup tab - paste your Deriv API token
echo   2. pick symbol / lots / risk limits
echo   3. Save EA settings - then Start EA bot
echo ============================================
pause
exit /b 0

:pipfallback
echo Direct install failed - trying a virtual environment...
%PY% -m venv "%HERE%\.venv" || goto :fail
"%HERE%\.venv\Scripts\python.exe" -m pip install --upgrade pip >nul 2>nul
"%HERE%\.venv\Scripts\python.exe" -m pip install "%~dp0..\.." || goto :fail
powershell -NoProfile -Command "$w=New-Object -ComObject WScript.Shell; $s=$w.CreateShortcut([Environment]::GetFolderPath('Desktop')+'\BoomCrash.lnk'); $s.TargetPath='%HERE%\.venv\Scripts\pythonw.exe'; $s.Arguments='\"%HERE%\..\..\pc\boomcrash_desktop.py\"'; $s.WorkingDirectory='%HERE%'; $s.Save()"
goto :installed

:fail
echo Installation failed. See messages above.
pause
exit /b 1

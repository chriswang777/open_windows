@echo off
setlocal
cd /d "%~dp0"

set "PYTHONW="
set "PYTHON="

REM Prefer pythonw with tkinter (no console window)
for /f "delims=" %%i in ('where pythonw 2^>nul') do (
    "%%i" -c "import tkinter" >nul 2>&1
    if not errorlevel 1 (
        set "PYTHONW=%%i"
        goto :found_pythonw
    )
)

REM Fall back to python.exe with tkinter, launched hidden via VBS
for /f "delims=" %%i in ('where python 2^>nul') do (
    "%%i" -c "import tkinter" >nul 2>&1
    if not errorlevel 1 (
        set "PYTHON=%%i"
        goto :found_python
    )
)

echo ERROR: Python 3.8+ with tkinter not found
pause
exit /b 1

:found_pythonw
echo [OK] Python: %PYTHONW%
start "" "%PYTHONW%" "%~dp0window_switcher.pyw"
echo [OK] Started. Icon should be in system tray.
timeout /t 2 /nobreak >nul
exit /b 0

:found_python
echo [OK] Python: %PYTHON%
set "VBS=%TEMP%\switcher_run.vbs"
> "%VBS%" echo CreateObject("WScript.Shell").Run """%PYTHON%"" ""%~dp0window_switcher.pyw""", 0, False
cscript //nologo "%VBS%"
del "%VBS%"
echo [OK] Started. Icon should be in system tray.
timeout /t 2 /nobreak >nul
exit /b 0

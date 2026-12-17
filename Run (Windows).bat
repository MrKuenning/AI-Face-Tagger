@echo off
setlocal
cd /d "%~dp0"

:: Optional debug flag: pass --console to keep a terminal window attached
if /i "%~1"=="--console" (
    shift
    if exist ".venv\Scripts\python.exe" (
        ".venv\Scripts\python.exe" app\main.py %*
    ) else (
        python app\main.py %*
    )
    if errorlevel 1 pause
    endlocal
    exit /b %errorlevel%
)

if exist ".venv\Scripts\pythonw.exe" (
    set "PYTHONW_EXE=.venv\Scripts\pythonw.exe"
) else (
    where pythonw >nul 2>nul
    if errorlevel 1 (
        echo [ERROR] Python not found. Please run "Install (Windows).bat" first.
        pause
        exit /b 1
    )
    set "PYTHONW_EXE=pythonw"
)

start "" "%PYTHONW_EXE%" app\main.py %*
endlocal

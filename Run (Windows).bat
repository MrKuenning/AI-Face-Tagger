@echo off
setlocal
cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" (
    set "PYTHON_EXE=.venv\Scripts\python.exe"
) else (
    where python >nul 2>nul
    if errorlevel 1 (
        echo [ERROR] Python not found. Please run install.bat first.
        pause
        exit /b 1
    )
    echo [NOTE] Virtual environment .venv not found; using system Python.
    set "PYTHON_EXE=python"
)

"%PYTHON_EXE%" app\main.py %*
if errorlevel 1 (
    echo.
    echo [ERROR] Application exited with error code %errorlevel%.
    echo If dependencies are missing, please run install.bat first.
    pause
)

endlocal

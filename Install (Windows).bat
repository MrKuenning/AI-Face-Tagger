@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0"

echo ============================================================
echo   AI Face Tagger - Installation Script
echo ============================================================
echo.

REM Check for Python
where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python was not found on your PATH.
    echo Please install Python 3.10+ from https://www.python.org/downloads/
    echo and check "Add Python to PATH" during installation.
    echo.
    pause
    exit /b 1
)

for /f "tokens=2 delims= " %%v in ('python --version 2^>^&1') do set PYVER=%%v
echo Found Python %PYVER%

REM Create virtual environment if needed
if not exist ".venv\Scripts\python.exe" (
    echo.
    echo Creating virtual environment in .venv ...
    python -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Failed to create virtual environment.
        pause
        exit /b 1
    )
) else (
    echo Virtual environment .venv already exists.
)

echo.
echo Upgrading pip...
".venv\Scripts\python.exe" -m pip install --upgrade pip

echo.
echo Installing dependencies from requirements.txt ...
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo.
    echo [ERROR] Failed to install Python dependencies.
    pause
    exit /b 1
)

REM GPU Acceleration Backend Choice
echo.
echo Select ONNX Runtime backend for face detection:
echo   [1] NVIDIA CUDA 13 GPU (Recommended for RTX 50-series / Blackwell)
echo   [2] NVIDIA CUDA 12 GPU (RTX 20/30/40-series)
echo   [3] DirectML GPU (AMD / Intel / Windows fallback)
echo   [4] CPU only (Slowest)
choice /C 1234 /N /M "Choose backend [1, 2, 3, or 4]: "
set BACKEND_CHOICE=%errorlevel%

if "%BACKEND_CHOICE%"=="1" (
    echo.
    echo Switching cleanly to latest onnxruntime-gpu + CUDA 13 / cuDNN 9 runtime wheels...
    ".venv\Scripts\python.exe" -m pip uninstall -y onnxruntime onnxruntime-gpu onnxruntime-directml nvidia-cuda-runtime-cu12 nvidia-cudnn-cu12 nvidia-cublas-cu12 nvidia-cufft-cu12 nvidia-curand-cu12 nvidia-cuda-nvrtc-cu12 nvidia-nvjitlink-cu12
    if exist ".venv\Lib\site-packages\onnxruntime" rmdir /s /q ".venv\Lib\site-packages\onnxruntime"
    if exist ".venv\Lib\site-packages\nvidia" rmdir /s /q ".venv\Lib\site-packages\nvidia"
    ".venv\Scripts\python.exe" -m pip install --no-cache-dir --force-reinstall onnxruntime-gpu "nvidia-cuda-runtime<13.5" nvidia-cublas nvidia-cufft nvidia-curand "nvidia-cuda-nvrtc<13.5" "nvidia-nvjitlink<13.5" nvidia-cudnn-cu13
) else if "%BACKEND_CHOICE%"=="2" (
    echo.
    echo Switching cleanly to onnxruntime-gpu 1.22.0 + CUDA 12 / cuDNN 9 runtime wheels...
    ".venv\Scripts\python.exe" -m pip uninstall -y onnxruntime onnxruntime-gpu onnxruntime-directml nvidia-cuda-runtime nvidia-cublas nvidia-cufft nvidia-curand nvidia-cuda-nvrtc nvidia-nvjitlink nvidia-cudnn-cu13
    if exist ".venv\Lib\site-packages\onnxruntime" rmdir /s /q ".venv\Lib\site-packages\onnxruntime"
    if exist ".venv\Lib\site-packages\nvidia" rmdir /s /q ".venv\Lib\site-packages\nvidia"
    ".venv\Scripts\python.exe" -m pip install --no-cache-dir --force-reinstall "onnxruntime-gpu==1.22.0" nvidia-cuda-runtime-cu12 nvidia-cudnn-cu12 nvidia-cublas-cu12 nvidia-cufft-cu12 nvidia-curand-cu12 nvidia-cuda-nvrtc-cu12 nvidia-nvjitlink-cu12
) else if "%BACKEND_CHOICE%"=="3" (
    echo.
    echo Switching cleanly to onnxruntime-directml...
    ".venv\Scripts\python.exe" -m pip uninstall -y onnxruntime onnxruntime-gpu onnxruntime-directml
    if exist ".venv\Lib\site-packages\onnxruntime" rmdir /s /q ".venv\Lib\site-packages\onnxruntime"
    ".venv\Scripts\python.exe" -m pip install --no-cache-dir onnxruntime-directml
)

echo.
echo Verifying ONNX Runtime...
".venv\Scripts\python.exe" -c "import onnxruntime as ort; assert hasattr(ort, 'InferenceSession'), 'Missing InferenceSession'; print('ONNX Runtime OK:', ort.__version__, ort.get_available_providers())"
if errorlevel 1 (
    echo.
    echo [WARNING] ONNX Runtime verification failed. Reinstalling CPU onnxruntime cleanly...
    ".venv\Scripts\python.exe" -m pip uninstall -y onnxruntime onnxruntime-gpu onnxruntime-directml
    if exist ".venv\Lib\site-packages\onnxruntime" rmdir /s /q ".venv\Lib\site-packages\onnxruntime"
    ".venv\Scripts\python.exe" -m pip install --no-cache-dir onnxruntime
)

echo.
REM Check ExifTool availability
where exiftool >nul 2>nul
if %errorlevel%==0 (
    for /f "delims=" %%e in ('exiftool -ver 2^>^&1') do set ETVER=%%e
    echo ExifTool detected - version !ETVER!
) else if exist "%LOCALAPPDATA%\Programs\ExifTool\ExifTool.exe" (
    echo ExifTool detected at "%LOCALAPPDATA%\Programs\ExifTool\ExifTool.exe".
) else (
    echo [NOTE] ExifTool was not found on PATH.
    echo ExifTool is needed to save face tags back to photo files.
    where winget >nul 2>nul
    if !errorlevel!==0 (
        choice /C YN /M "Install ExifTool automatically now via winget"
        if !errorlevel!==1 (
            echo Installing ExifTool via winget...
            winget install --id OliverBetz.ExifTool -e --accept-source-agreements --accept-package-agreements
        )
    ) else (
        echo You can install it from: https://exiftool.org/
    )
)

echo.
echo ============================================================
echo   Installation complete! Run run.bat to start the app.
echo ============================================================
echo.
pause
endlocal

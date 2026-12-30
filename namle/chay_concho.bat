@echo off
setlocal
chcp 65001 >nul
title ConCho Meme Reaction

set "SCRIPT_DIR=%~dp0"
set "VENV_PY=%SCRIPT_DIR%.venv_concho\Scripts\python.exe"
set "APP_PY=%SCRIPT_DIR%concho.py"

if not exist "%VENV_PY%" (
    echo [LOI] Khong tim thay moi truong ao: "%VENV_PY%"
    echo Hay tao lai namle\.venv_concho voi Python 3.11 va cai opencv-python, mediapipe, pillow, numpy.
    pause
    exit /b 1
)

echo [INFO] Dang khoi chay ConCho Meme Reaction...
echo [INFO] Python: "%VENV_PY%"
"%VENV_PY%" "%APP_PY%" %*
set "EXIT_CODE=%ERRORLEVEL%"

if not "%EXIT_CODE%"=="0" (
    echo.
    echo [LOI] Chuong trinh ket thuc voi ma loi %EXIT_CODE%.
    pause
)

exit /b %EXIT_CODE%

@echo off
chcp 65001 >nul
cd /d %~dp0

where python >nul 2>&1
if errorlevel 1 (
    echo [錯誤] 找不到 Python，請先安裝 Python 3.8 以上並勾選 "Add to PATH"
    pause
    exit /b
)

python -c "import cv2, numpy, tkinter, rapidocr_onnxruntime" >nul 2>&1
if errorlevel 1 (
    echo 第一次執行，安裝必要套件...
    python -m pip install -r requirements.txt
)

where pythonw >nul 2>&1
if errorlevel 1 (
    python gift_gui.py
) else (
    start "" pythonw gift_gui.py
)

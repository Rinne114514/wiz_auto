@echo off
chcp 65001 >nul
cd /d %~dp0
echo ===== 目前使用的 Python =====
where python
where pythonw
python -c "import sys; print(sys.executable); print(sys.version)"
echo.
echo ===== 檢查 OCR 套件 =====
python -c "from rapidocr_onnxruntime import RapidOCR; RapidOCR(); print('OCR 正常')"
if not errorlevel 1 goto ok

echo.
echo ===== 重新安裝 OCR 套件 =====
python -m pip install --upgrade pip
python -m pip install --force-reinstall rapidocr_onnxruntime onnxruntime
echo.
echo ===== 再檢查一次 =====
python -c "from rapidocr_onnxruntime import RapidOCR; RapidOCR(); print('OCR 正常')"
if not errorlevel 1 goto ok

echo.
echo [失敗] 請把這個視窗的全部內容截圖給 Claude
pause
exit /b

:ok
echo.
echo 完成，可以重新開啟「禮物盒介面.cmd」
pause

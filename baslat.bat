@echo off
chcp 65001 >nul
echo ========================================
echo  Belge OCR ve Akil Özetleme Paneli
echo  http://127.0.0.1:5000
echo ========================================

cd /d "%~dp0"

if not exist "ocr-panel\venv" (
    echo Sanal ortam olusturuluyor...
    py -m venv ocr-panel\venv
    if errorlevel 1 (
        echo Python bulunamadi. Lutfen Python 3.10+ kurun.
        pause
        exit /b 1
    )
)

call ocr-panel\venv\Scripts\activate.bat

echo Paketler kontrol ediliyor...
py -m pip install -r ocr-panel\requirements.txt

echo Tarayici aciliyor...
start "" "http://127.0.0.1:5000"

echo Sunucu baslatiliyor...
py ocr-panel\app.py

pause
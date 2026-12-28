import os
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OCR_DIR = ROOT / "ocr-panel"
VENV_DIR = OCR_DIR / "venv"
REQUIREMENTS = OCR_DIR / "requirements.txt"
APP = OCR_DIR / "app.py"
URL = "http://127.0.0.1:5000"


def python_exe():
    if os.name == "nt":
        return VENV_DIR / "Scripts" / "python.exe"
    return VENV_DIR / "bin" / "python"


def main():
    # Sanal ortam yoksa oluştur
    if not VENV_DIR.exists():
        print("Sanal ortam olusturuluyor...")
        subprocess.check_call([sys.executable, "-m", "venv", str(VENV_DIR)])

    py = python_exe()

    # Paketleri kur / güncelle
    print("Paketler kontrol ediliyor...")
    subprocess.check_call([str(py), "-m", "pip", "install", "-r", str(REQUIREMENTS)])

    # Sunucuyu başlat (arka planda)
    print("Sunucu baslatiliyor...")
    proc = subprocess.Popen([str(py), str(APP)], cwd=str(OCR_DIR))

    # Tarayıcıyı aç (sunucunun ayağa kalkmasını bekle)
    time.sleep(2)
    webbrowser.open(URL)
    print(f"Tarayici acildi: {URL}")

    try:
        proc.wait()
    except KeyboardInterrupt:
        proc.terminate()
        print("\nSunucu durduruldu.")


if __name__ == "__main__":
    main()

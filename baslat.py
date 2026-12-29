import os
import socket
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
DEFAULT_PORT = 5000
PORT_CANDIDATES = [5000, 5002, 5003, 5004, 5005, 5006, 5007, 5008, 5009, 5010]


def find_free_port():
    for port in PORT_CANDIDATES:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.settimeout(1)
                if s.connect_ex(("127.0.0.1", port)) != 0:
                    return port
        except Exception:
            return port
    # Fallback: let OS pick
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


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

    port = find_free_port()
    url = f"http://127.0.0.1:{port}"
    print(f"Bos port bulundu: {port}")

    # Sunucuyu başlat (arka planda)
    print("Sunucu baslatiliyor...")
    env = os.environ.copy()
    env["PORT"] = str(port)
    proc = subprocess.Popen([str(py), str(APP)], cwd=str(OCR_DIR), env=env)

    # Tarayıcıyı aç (sunucunun ayağa kalkmasını bekle)
    time.sleep(2)
    webbrowser.open(url)
    print(f"Tarayici acildi: {url}")

    try:
        proc.wait()
    except KeyboardInterrupt:
        proc.terminate()
        print("\nSunucu durduruldu.")


if __name__ == "__main__":
    main()

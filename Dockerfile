FROM python:3.11-slim

# Sistem kütüphaneleri (OpenCV, PyMuPDF vb. için)
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 \
    libglib2.0-0 \
    fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Bağımlılıkları kur
COPY ocr-panel/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

# Uygulama kodlarını kopyala
COPY ocr-panel /app

# Port ve yazma izni ayarları
ENV PORT=7860
ENV CLOUD_MODE=1
RUN chmod -R 777 /app

EXPOSE 7860

CMD ["python", "app.py"]

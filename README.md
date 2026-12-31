🌐 🌐 **Canlı Web Uygulaması (Ücretsiz Deneyin):** [https://kvkk-belge-analiz-studyosu.onrender.com](https://kvkk-belge-analiz-studyosu.onrender.com)
<img width="1910" height="866" alt="Ekran görüntüsü 2026-12-28 154021" src="https://github.com/user-attachments/assets/fb62b6e0-0a76-4f27-a51f-dc49d9ed7afb" />
# Belge OCR ve Akıllı Özetleme Paneli

Yerel (localhost:5000) çalışan, **%100 yerel ve API'siz** mimariye sahip Flask tabanlı belge OCR, temizleme, akıllı özetleme ve dışa aktarım paneli. GPU gerektirmez, veriler cihazınızdan çıkmaz.

## Klasör yapısı

```
Proje/
├── baslat.py                 # Tek tıkla başlatıcı (Python)
├── .gitignore
├── README.md
└── ocr-panel/
    ├── app.py                # Flask uygulaması & API
    ├── requirements.txt
    ├── services/
    │   ├── ocr_service.py
    │   ├── cleaner_service.py
    │   └── summary_service.py
    ├── templates/
    │   └── index.html
    ├── static/
    │   ├── app.js
    │   └── styles.css
    ├── uploads/              # Yüklenen dosyalar (.gitkeep ile korunur)
    ├── outputs/              # Dışa aktarılan metinler
    └── documents.db          # SQLite (ilk çalıştırmada otomatik oluşur)
```

## Kurulum

### Yöntem 1: Tek tıkla

`python baslat.py` komutunu çalıştırın (veya dosyayı çift tıklayın). Sanal ortam (venv) yoksa otomatik oluşturulur, gerekli paketler yüklenir ve `http://127.0.0.1:5000` adresi tarayıcıda açılır.

### Yöntem 2: Elle

```powershell
py -m venv ocr-panel\venv
ocr-panel\venv\Scripts\activate
py -m pip install -r ocr-panel\requirements.txt
py ocr-panel\app.py
```

Sonra tarayıcıda `http://localhost:5000` veya `http://127.0.0.1:5000` adresini açın.

## Özellikler

- **%100 Yerel ve API'siz Mimari**: Hiçbir dış servis veya API anahtarı gerektirmez. Tüm işleme yerel makinede yapılır.
- **Türkçe BERT NER + Regex KVKK Gizleme**: Türkçe BERT tabanlı NER modeli ile kişi ve konum tespiti; T.C. Kimlik No, telefon, e-posta, IBAN, tarih gibi kalıplar Regex ile maskelenir.
- **PDF & Görsel Üzerinde Kalıcı Siyah Şerit (Visual Redaction)**: Sansürlü PDF çıktısında hassas veriler siyah şerit ile kalıcı olarak kapatılır (fitz redaction).
- **Toplu Yükleme & Excel Aktarımı**: Birden fazla dosyayı aynı anda yükleyin; tüm belgeleri veya tekil belgeleri Excel (.xlsx) olarak dışa aktarın.
- **KVKK Korumalı Akıllı Arama**: Kayıtlı belgeler içinde arama yapın; maskeleme anahtarına göre gizli veriler arama sonuçlarında korunur.
- **OCR Motoru**: Dijital PDF'lerde PyMuPDF native metin; taranmış PDF'lerde RapidOCR (primary) → Tesseract (fallback). OpenCV ön işleme (gri tonlama, deskew, CLAHE).
- **Temizleme & Özetleme**: Gürültü satırlarını ayıklar, "Anahtar: Değer" çiftlerini çıkarır, 3-4 cümlelik özet üretir.
- **Düzenleme & Yeniden İşleme**: OCR metnini düzenleyip özeti güncelleyin; kayıtlı belgeleri yeniden işleyin.
- **Dışa Aktarım**: CSV, JSON, Markdown ve Türkçe karakterli A4 PDF.
- **Belge Silme**: Kayıtlı belgeleri tek tıkla kalıcı olarak silin (DB + disk dosyası).
- **Veritabanı**: SQLite (`documents.db`), tüm yollar `Path(__file__).resolve().parent` ile sabitlenmiştir.

## API endpointleri

| Metod | Yol | Açıklama |
|-------|-----|----------|
| GET | `/` | Web arayüzü |
| POST | `/api/upload` | Dosya yükle ve işle (`mask=1`) |
| GET | `/api/documents` | Kayıtlı belge listesi |
| GET | `/api/document/<id>` | Belge detayı |
| PUT/POST | `/api/document/<id>/text` | OCR metnini kaydet ve özeti yenile |
| POST | `/api/document/<id>/reprocess` | Belgeyi yeniden işle |
| GET | `/api/document/<id>/download` | Orijinal dosyayı indir |
| GET | `/api/document/<id>/redacted-pdf` | Sansürlü PDF indir |
| GET | `/api/export/<id>?format=csv\|json\|md\|pdf&mask=1` | Tekil dışa aktarım |
| GET | `/api/export/excel?doc_id=<id>&mask=1` | Excel dışa aktarım (tekil veya tümü) |
| DELETE | `/api/document/<id>` | Belgeyi kalıcı olarak sil |

## Kısıtlamalar

- Geliştirme sunucusu (`debug=True`), üretimde production WSGI sunucusu önerilir.
- Tesseract fallback'ı kullanmak için sistemde Tesseract OCR kurulu ve PATH'te olmalıdır.
- PDF native metin çıkamayan taranmış PDF'lerde OCR kalitesi görüntü çözünürlüğüne bağlıdır.

## Güvenlik

Kişisel veriler (T.C. kimlik no, telefon, e-posta vb.) hiçbir zaman dış servislere gönderilmez. Tüm işleme yerel makinede yapılır. GitHub'a yüklerken `documents.db`, `uploads/` ve `.env` dosyaları `.gitignore` ile hariç tutulmuştur.

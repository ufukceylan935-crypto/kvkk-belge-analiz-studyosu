# Belge OCR ve Akıllı Özetleme Paneli

Yerel (localhost:5000) Flask tabanlı belge OCR, temizleme, akıllı özetleme ve dışa aktarım paneli. GPU gerektirmez.

## Klasör yapısı

```
ocr-panel/
├── app.py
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
├── uploads/
├── outputs/
└── documents.db   (ilk çalıştırmada otomatik oluşur)
```

## Kurulum

### Yöntem 1: Tek tıkla (Windows)

`start.bat` dosyasını çift tıklayın. Gerekli Python paketleri yüklenir ve `http://127.0.0.1:5000` adresinde sunucu başlatılır.

### Yöntem 2: Elle

```powershell
py -m pip install -r ocr-panel\requirements.txt
py ocr-panel\app.py
```

Sonra tarayıcıda `http://localhost:5000` veya `http://127.0.0.1:5000` adresini açın.

## Özellikler

- **Yükleme:** PNG, JPG, JPEG, PDF (maks. 15 MB)
- **OCR:** Dijital PDF'lerde önce PyMuPDF native metin; boş/ kısaysa sayfa görüntüsüne RapidOCR (primary) → Tesseract (fallback). OpenCV ön işleme: gri tonlama, hafif deskew, CLAHE (orijinali bozmadan ayrı kopya).
- **Temizleme:** Gürültü satırlarını (:, -, **, 1-2 karakter) ayıklar; "Anahtar : Değer" çiftlerini çıkarır (`extracted_fields`).
- **Özet:** 3-4 cümlelik kısa özet + "Çıkarılan Alanlar" bloğu.
- **KVKK maskeleme:** "Kişisel veriyi maskele" anahtarı açıkken T.C. Kimlik No, tarih, anne/baba adı ve barkod/doğrulama satırları özet ve dışa aktarımlarda gizlenir.
- **Düzenleme:** OCR Metni sekmesinde düzenlenebilir textarea + "Kaydet ve Özeti Güncelle" (PUT /api/document/<id>/text).
- **Yeniden işleme:** Kayıtlı belgeler "Çevrim-içi İşle" ile tekrar OCR'e tabi tutulur.
- **Dışa aktarım:** CSV, JSON, Markdown ve Türkçe karakterli A4 (210×297 mm) PDF. `GET /api/export/<id>?format=csv|json|md|pdf&mask=1`.
- **Veritabanı:** SQLite (`documents.db`), tüm yollar `Path(__file__).resolve().parent` ile sabitlenmiştir.

## API endpointleri

| Metod | Yol | Açıklama |
|-------|-----|----------|
| GET | `/` | Web arayüzü |
| GET | `/favicon.ico` | 204 No Content |
| POST | `/api/upload` | Dosya yükle ve işle (`mask=1` form alanı ile maskeleme) |
| GET | `/api/documents` | Kayıtlı belge listesi |
| GET | `/api/document/<id>` | Belge detayı (`ocr_text`, `cleaned_text`, `summary`, `extracted_fields`, `error`) |
| PUT/POST | `/api/document/<id>/text` | OCR metnini kaydet ve özeti yenile |
| POST | `/api/document/<id>/reprocess` | Belgeyi yeniden OCR'e tabi tut |
| GET | `/api/document/<id>/download` | Orijinal dosyayı indir |
| GET | `/api/export/<id>?format=csv\|json\|md\|pdf&mask=1` | Dışa aktarım |

## Kısıtlamalar

- Geliştirme sunucusu (`debug=True`), üretimde production WSGI sunucusu önerilir.
- Tesseract fallback'ı kullanmak için sistemde Tesseract OCR kurulu ve PATH'te olmalıdır; yoksa sadece RapidOCR çalışır.
- PDF native metin çıkamayan taranmış PDF'lerde OCR kalitesi görüntü çözünürlüğüne bağlıdır.

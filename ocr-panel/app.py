import logging
import os
import csv
import io
import json
import difflib
import numpy as np
import fitz
import re as _re
import sqlite3
from datetime import datetime
from pathlib import Path
from flask import Flask, request, jsonify, send_from_directory, send_file, render_template, make_response
from werkzeug.utils import secure_filename

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("ocr-panel")

from services.ocr_service import OCRService
from services.cleaner_service import CleanerService
from services.summary_service import SummaryService, _get_turkish_ner
from services.kvkk_service import KVKKService

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_FOLDER = BASE_DIR / "uploads"
OUTPUT_FOLDER = BASE_DIR / "outputs"
DB_PATH = BASE_DIR / "documents.db"

ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "pdf", "webp"}
MAX_CONTENT_LENGTH = 15 * 1024 * 1024  # 15 MB

app = Flask(__name__, template_folder=str(BASE_DIR / "templates"), static_folder=str(BASE_DIR / "static"))
app.config["UPLOAD_FOLDER"] = str(UPLOAD_FOLDER)
app.config["OUTPUT_FOLDER"] = str(OUTPUT_FOLDER)
app.config["MAX_CONTENT_LENGTH"] = MAX_CONTENT_LENGTH

UPLOAD_FOLDER.mkdir(parents=True, exist_ok=True)
OUTPUT_FOLDER.mkdir(parents=True, exist_ok=True)

ocr_service = OCRService()
cleaner_service = CleanerService()
summary_service = SummaryService()
kvkk_service = KVKKService()


def get_db():
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                filename TEXT NOT NULL,
                original_filename TEXT NOT NULL,
                file_path TEXT NOT NULL,
                file_size INTEGER NOT NULL,
                mime_type TEXT NOT NULL,
                ocr_text TEXT,
                cleaned_text TEXT,
                summary TEXT,
                extracted_fields TEXT,
                created_at TEXT NOT NULL
            )
        """)
        cols = [r[1] for r in conn.execute("PRAGMA table_info(documents)").fetchall()]
        if "extracted_fields" not in cols:
            conn.execute("ALTER TABLE documents ADD COLUMN extracted_fields TEXT")
        if "doc_type" not in cols:
            conn.execute("ALTER TABLE documents ADD COLUMN doc_type TEXT")
        if "search_text" not in cols:
            conn.execute("ALTER TABLE documents ADD COLUMN search_text TEXT")
        if "search_text_masked" not in cols:
            conn.execute("ALTER TABLE documents ADD COLUMN search_text_masked TEXT")

        # Backfill search_text for existing rows
        try:
            rows = conn.execute(
                "SELECT id, original_filename, doc_type, summary, cleaned_text FROM documents"
            ).fetchall()
            for r in rows:
                st = " ".join([
                    _normalize_search_text(r["original_filename"]),
                    _normalize_search_text(r["doc_type"] or ""),
                    _normalize_search_text(r["summary"] or ""),
                    _normalize_search_text(r["cleaned_text"] or ""),
                ])
                conn.execute("UPDATE documents SET search_text = ? WHERE id = ?", (st, r["id"]))
        except Exception:
            logger.exception("search_text backfill hatası")

        # Backfill search_text_masked (masked) only for rows that don't have it yet
        try:
            rows = conn.execute(
                "SELECT id, original_filename, doc_type, summary, cleaned_text FROM documents "
                "WHERE search_text_masked IS NULL OR search_text_masked = ''"
            ).fetchall()
            for r in rows:
                st = _build_search_text(
                    r["original_filename"], r["doc_type"] or "",
                    kvkk_service.mask_text(r["cleaned_text"] or "", mask_pii=True, use_ner=True),
                    kvkk_service._mask_summary(r["summary"] or "", mask_pii=True),
                )
                conn.execute("UPDATE documents SET search_text_masked = ? WHERE id = ?", (st, r["id"]))
        except Exception:
            logger.exception("search_text_masked backfill hatası")


def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def _normalize_search_text(text):
    """Alt tire/tire -> boşluk, Türkçe karakterleri basitleştir, küçük harfe çevir."""
    if not text:
        return ""
    s = str(text).replace("_", " ").replace("-", " ")
    trans = str.maketrans({
        "İ": "i", "I": "i", "ı": "i",
        "Ş": "s", "ş": "s",
        "Ğ": "g", "ğ": "g",
        "Ü": "u", "ü": "u",
        "Ö": "o", "ö": "o",
        "Ç": "c", "ç": "c",
    })
    s = s.translate(trans)
    return s.lower()


def _build_search_text(original_filename, doc_type, cleaned_text, summary, mask_pii=False):
    if mask_pii:
        cleaned_text = kvkk_service.mask_text(cleaned_text or "", mask_pii=True, use_ner=True)
        summary = kvkk_service._mask_summary(summary or "", mask_pii=True)
    return " ".join([
        _normalize_search_text(original_filename),
        _normalize_search_text(doc_type),
        _normalize_search_text(cleaned_text or ""),
        _normalize_search_text(summary or ""),
    ])


def _to_row_dict(row):
    d = dict(row)
    if d.get("extracted_fields"):
        try:
            d["extracted_fields"] = json.loads(d["extracted_fields"])
        except Exception:
            d["extracted_fields"] = {}
    else:
        d["extracted_fields"] = {}
    return d


def _process_file(file_path, ext):
    ext = ext.lower()
    ocr_result = ocr_service.extract_text(file_path, ext)
    ocr_text = ocr_result.get("text", "")
    ocr_status = ocr_result.get("status", "ok")
    ocr_error = ocr_result.get("error")

    cleaned_text = cleaner_service.clean(ocr_text)

    summary, masked_fields = summary_service.summarize(cleaned_text)

    return {
        "ocr_text": ocr_text,
        "cleaned_text": cleaned_text,
        "summary": summary,
        "extracted_fields": masked_fields,
        "ocr_status": ocr_status,
        "ocr_error": ocr_error,
    }


def _save_document(filename, original_filename, file_path, file_size, mime_type, data):
    created_at = datetime.utcnow().isoformat()
    doc_type = _summary_value(data.get("summary") or "", "Belge Türü") or "Genel Belge"
    search_text = " ".join([
        _normalize_search_text(original_filename),
        _normalize_search_text(doc_type),
        _normalize_search_text(data.get("cleaned_text") or ""),
        _normalize_search_text(data.get("summary") or ""),
    ])
    search_text_masked = _build_search_text(
        original_filename, doc_type,
        kvkk_service.mask_text(data.get("cleaned_text") or "", mask_pii=True, use_ner=True),
        kvkk_service._mask_summary(data.get("summary") or "", mask_pii=True),
    )
    with get_db() as conn:
        cur = conn.execute(
            """INSERT INTO documents
               (filename, original_filename, file_path, file_size, mime_type, ocr_text, cleaned_text, summary, extracted_fields, created_at, doc_type, search_text, search_text_masked)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (filename, original_filename, file_path, file_size, mime_type,
             data["ocr_text"], data["cleaned_text"], data["summary"],
             json.dumps(data.get("extracted_fields", {}), ensure_ascii=False), created_at, doc_type, search_text, search_text_masked),
        )
        doc_id = cur.lastrowid
    data["id"] = doc_id
    data["filename"] = original_filename
    data["file_size"] = file_size
    data["mime_type"] = mime_type
    data["created_at"] = created_at
    return data


def get_document_row(doc_id):
    with get_db() as conn:
        row = conn.execute(
            """SELECT id, filename, original_filename, file_path, file_size, mime_type,
                      ocr_text, cleaned_text, summary, extracted_fields, created_at
                   FROM documents WHERE id = ?""",
            (doc_id,),
        ).fetchone()
    return row


def _update_text_and_summary(doc_id, ocr_text, mask_pii=False):
    cleaned_text = cleaner_service.clean(ocr_text)
    summary, masked_fields = summary_service.summarize(cleaned_text, mask_pii=mask_pii)

    if mask_pii:
        ocr_text = kvkk_service.mask_text(ocr_text, mask_pii=True)
        cleaned_text = kvkk_service.mask_text(cleaned_text, mask_pii=True)
        # summary ve masked_fields zaten summarize içinde maskelendi

    stored_fields = masked_fields

    with get_db() as conn:
        conn.execute(
            """UPDATE documents
               SET ocr_text = ?, cleaned_text = ?, summary = ?, extracted_fields = ?
               WHERE id = ?""",
            (ocr_text, cleaned_text, summary,
             json.dumps(stored_fields, ensure_ascii=False), doc_id),
        )
    return get_document_row(doc_id)


def _mask_export_data(data):
    data["summary"] = kvkk_service._mask_summary(data.get("summary") or "", mask_pii=True)
    data["extracted_fields"] = kvkk_service.mask_fields(
        data.get("extracted_fields") or {}, mask_pii=True
    )
    return data


def _summary_value(summary, label):
    match = _re.search(rf"(?m)^{_re.escape(label)}:\s*(.+?)\s*$", summary or "")
    return match.group(1).strip() if match else ""


def _excel_date(value):
    try:
        return datetime.fromisoformat(value).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return value or ""


def _excel_field_text(fields):
    if not fields:
        return ""
    return "\n".join(f"{key}: {value}" for key, value in fields.items())


def _excel_column_width(values, min_width=12, max_width=60):
    longest = 0
    for value in values:
        text = "" if value is None else str(value)
        for line in text.splitlines():
            longest = max(longest, len(line))
    return max(min_width, min(max_width, longest + 2))


@app.route("/")
def index():
    cloud_mode = os.environ.get("CLOUD_MODE") == "1"
    return render_template("index.html", cloud_mode=cloud_mode)


@app.route("/favicon.ico")
def favicon():
    return "", 204


@app.route("/api/sample-document", methods=["POST"])
def sample_document():
    """Örnek belge oluştur ve işle (ziyaretçiler için demo)."""
    try:
        import fitz as _fitz
        sample_text = """YÜKSEKÖĞRETİM KURULU BAŞKANLIĞI
17.12.2026
ÖĞRENCİ BELGESİ
Adı / Soyadı
AHMET YILMAZ
Anne Adı
FATMA
Baba Adı
MEHMET
Doğum Tarihi / Uyruğu
25.03.2003 / TÜRKİYE CUMHURİYETİ
Kayıt Tarihi
22.08.2022
Eğitim Türü / Öğrenim Süresi
İKİNCİ ÖĞRETİM / 2
40231521424
T.C. Kimlik No
İlgili Makama
: Aktif Öğrenci
Öğrencilik Durumu
Sınıf
: 2. SINIF
Program
GİRESUN ÜNİVERSİTESİ/TEKNİK BİLİMLER MESLEK
YÜKSEKOKULU/BİLGİSAYAR TEKNOLOJİLERİ BÖLÜMÜ
IBAN: TR330006100519786457841326
Telefon: 0532 123 45 67
E-posta: ahmet.yilmaz@example.com
Adres: Atatürk Mah. Cumhuriyet Cad. No: 15 Daire: 3 Giresun
"""
        doc = _fitz.open()
        page = doc.new_page(width=595, height=842)
        y = 50
        for line in sample_text.split("\n"):
            page.insert_text((50, y), line, fontsize=11)
            y += 16
        pdf_bytes = doc.write()
        doc.close()

        timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S_%f")
        filename = f"{timestamp}_ornek_belge.pdf"
        file_path = str(UPLOAD_FOLDER / filename)
        with open(file_path, "wb") as f:
            f.write(pdf_bytes)

        file_size = os.path.getsize(file_path)
        mime_type = "application/pdf"
        ext = "pdf"

        data = _process_file(file_path, ext)
        response = _save_document(filename, "ornek_belge.pdf", file_path, file_size, mime_type, data)
        response["message"] = "Örnek belge başarıyla işlendi."
        return jsonify(response), 201
    except Exception as exc:
        logger.exception("Örnek belge hatası")
        return jsonify({"error": f"Örnek belge işlenemedi: {str(exc)}"}), 500
    if "file" not in request.files:
        return jsonify({"error": "Dosya gönderilmedi. 'file' alanı gereklidir."}), 400

    file = request.files["file"]
    if file.filename == "":
        return jsonify({"error": "Dosya seçilmedi."}), 400

    if not allowed_file(file.filename):
        return jsonify({"error": "Desteklenmeyen dosya türü. PNG, JPG, JPEG, WEBP veya PDF yükleyin."}), 400

    mask_pii = request.form.get("mask", "0") == "1"

    try:
        original_filename = secure_filename(file.filename)
        ext = original_filename.rsplit(".", 1)[1].lower()
        timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S_%f")
        filename = f"{timestamp}_{original_filename}"
        file_path = str(UPLOAD_FOLDER / filename)
        file.save(file_path)

        file_size = os.path.getsize(file_path)
        mime_type = file.mimetype or "application/octet-stream"

        data = _process_file(file_path, ext)

        if mask_pii:
            data["ocr_text"] = kvkk_service.mask_text(data.get("ocr_text") or "", mask_pii=True)
            data["cleaned_text"] = kvkk_service.mask_text(data.get("cleaned_text") or "", mask_pii=True)
            data["summary"] = kvkk_service._mask_summary(data.get("summary") or "", mask_pii=True)
            data["extracted_fields"] = kvkk_service.mask_fields(
                data.get("extracted_fields") or {}, mask_pii=True
            )

        out_name = f"{timestamp}_{original_filename.rsplit('.', 1)[0]}.txt"
        out_path = str(OUTPUT_FOLDER / out_name)
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(f"OCR Metni:\n{data['ocr_text']}\n\nTemizlenmiş Metin:\n{data['cleaned_text']}\n\nÖzet:\n{data['summary']}\n")

        response = _save_document(filename, original_filename, file_path, file_size, mime_type, data)
        response["message"] = "Dosya başarıyla işlendi."
        return jsonify(response), 201

    except Exception as exc:
        logger.exception("Upload hatası")
        return jsonify({"error": f"İşlem sırasında hata oluştu: {str(exc)}"}), 500


@app.route("/api/documents", methods=["GET"])
def list_documents():
    try:
        q = (request.args.get("q") or "").strip()
        mask = request.args.get("mask", "0") == "1"
        with get_db() as conn:
            if q:
                tokens = [_normalize_search_text(t) for t in q.split() if t.strip()]
                search_col = "search_text_masked" if mask else "search_text"
                clauses = [f"{search_col} LIKE ?"] * len(tokens)
                params = [f"%{t}%" for t in tokens]
                rows = conn.execute(
                    f"""SELECT id, original_filename, file_size, doc_type, created_at
                        FROM documents WHERE {' AND '.join(clauses)}
                        ORDER BY id DESC""",
                    params,
                ).fetchall()
            else:
                rows = conn.execute(
                    """SELECT id, original_filename, file_size, doc_type, created_at
                       FROM documents ORDER BY id DESC"""
                ).fetchall()
        documents = [_to_row_dict(row) for row in rows]
        return jsonify({"documents": documents, "count": len(documents)}), 200
    except Exception as exc:
        logger.exception("Listeleme hatası")
        return jsonify({"error": f"Listeleme hatası: {str(exc)}"}), 500


@app.route("/api/document/<int:doc_id>", methods=["GET"])
def get_document(doc_id):
    try:
        mask = request.args.get("mask", "0") == "1"
        row = get_document_row(doc_id)
        if row is None:
            return jsonify({"error": "Belge bulunamadı."}), 404
        data = _to_row_dict(row)

        # Özet ve çıkarılan alanları temizlenmiş metinden yeniden hesapla
        summary, masked_fields = summary_service.summarize(
            data.get("cleaned_text") or "", mask_pii=mask
        )
        data["summary"] = summary
        data["extracted_fields"] = masked_fields

        if mask:
            data["cleaned_text"] = kvkk_service.mask_text(
                data.get("cleaned_text") or "", mask_pii=True
            )
            data["ocr_text"] = kvkk_service.mask_text(
                data.get("ocr_text") or "", mask_pii=True
            )

        return jsonify(data), 200
    except Exception as exc:
        logger.exception("Detay hatası")
        return jsonify({"error": f"Detay hatası: {str(exc)}"}), 500


@app.route("/api/document/<int:doc_id>", methods=["DELETE"])
def delete_document(doc_id):
    try:
        row = get_document_row(doc_id)
        if row is None:
            return jsonify({"error": "Belge bulunamadı."}), 404
        file_path = row["file_path"]
        with get_db() as conn:
            conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
        try:
            if file_path and os.path.exists(file_path):
                os.remove(file_path)
        except Exception as exc:
            logger.warning("Dosya silinemedi %s: %s", file_path, exc)
        return jsonify({"status": "ok"}), 200
    except Exception as exc:
        logger.exception("Silme hatası")
        return jsonify({"error": f"Silme hatası: {str(exc)}"}), 500


@app.route("/api/document/<int:doc_id>/text", methods=["PUT", "POST"])
def update_document_text(doc_id):
    try:
        row = get_document_row(doc_id)
        if row is None:
            return jsonify({"error": "Belge bulunamadı."}), 404

        payload = request.get_json(silent=True) or {}
        ocr_text = payload.get("ocr_text")
        if ocr_text is None:
            return jsonify({"error": "ocr_text alanı gerekli."}), 400

        updated_row = _update_text_and_summary(doc_id, ocr_text)
        return jsonify(_to_row_dict(updated_row)), 200
    except Exception as exc:
        logger.exception("Metin güncelleme hatası")
        return jsonify({"error": f"Güncelleme hatası: {str(exc)}"}), 500


@app.route("/api/document/<int:doc_id>/reprocess", methods=["POST"])
def reprocess_document(doc_id):
    try:
        row = get_document_row(doc_id)
        if row is None:
            return jsonify({"error": "Belge bulunamadı."}), 404

        file_path = row["file_path"]
        ext = os.path.splitext(file_path)[1].lstrip(".").lower()
        mask_pii = request.form.get("mask", "0") == "1"

        data = _process_file(file_path, ext)
        updated_row = _update_text_and_summary(doc_id, data["ocr_text"], mask_pii=mask_pii)
        updated_row = _to_row_dict(updated_row)
        updated_row["ocr_status"] = data.get("ocr_status")
        updated_row["ocr_error"] = data.get("ocr_error")

        out_name = f"reprocess_{doc_id}_{row['original_filename'].rsplit('.', 1)[0]}.txt"
        out_path = str(OUTPUT_FOLDER / out_name)
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(
                f"OCR Metni:\n{updated_row.get('ocr_text') or ''}\n\n"
                f"Temizlenmiş Metin:\n{updated_row.get('cleaned_text') or ''}\n\n"
                f"Özet:\n{updated_row.get('summary') or ''}\n"
            )

        return jsonify(_to_row_dict(updated_row)), 200
    except Exception as exc:
        logger.exception("Yeniden işleme hatası")
        return jsonify({"error": f"Yeniden işleme hatası: {str(exc)}"}), 500


@app.route("/api/document/<int:doc_id>/download", methods=["GET"])
def download_document(doc_id):
    try:
        row = get_document_row(doc_id)
        if row is None:
            return jsonify({"error": "Belge bulunamadı."}), 404
        return send_from_directory(
            os.path.dirname(row["file_path"]),
            os.path.basename(row["file_path"]),
            as_attachment=True,
            download_name=row["original_filename"],
        )
    except Exception as exc:
        logger.exception("İndirme hatası")
        return jsonify({"error": f"İndirme hatası: {str(exc)}"}), 500


@app.route("/api/export/<int:doc_id>", methods=["GET"])
def export_document(doc_id):
    try:
        row = get_document_row(doc_id)
        if row is None:
            return jsonify({"error": "Belge bulunamadı."}), 404

        fmt = request.args.get("format", "json").lower()
        mask = request.args.get("mask", "0") == "1"

        data = _to_row_dict(row)
        if mask:
            data["summary"] = kvkk_service._mask_summary(data.get("summary") or "", mask_pii=True)
            data["cleaned_text"] = kvkk_service.mask_text(data.get("cleaned_text") or "", mask_pii=True)
            data["ocr_text"] = kvkk_service.mask_text(data.get("ocr_text") or "", mask_pii=True)
            data["extracted_fields"] = kvkk_service.mask_fields(
                data.get("extracted_fields") or {}, mask_pii=True
            )

        if fmt == "json":
            content = json.dumps(data, ensure_ascii=False, indent=2)
            resp = make_response(content)
            resp.headers["Content-Type"] = "application/json; charset=utf-8"
            resp.headers["Content-Disposition"] = f'attachment; filename="belge_{doc_id}.json"'
            return resp

        if fmt == "csv":
            output = io.StringIO()
            writer = csv.writer(output)
            writer.writerow(["id", "original_filename", "file_size", "mime_type", "created_at",
                             "summary", "cleaned_text", "ocr_text", "extracted_fields"])
            writer.writerow([
                data["id"], data["original_filename"], data["file_size"], data["mime_type"],
                data["created_at"], data.get("summary") or "", data.get("cleaned_text") or "",
                data.get("ocr_text") or "", json.dumps(data.get("extracted_fields") or {}, ensure_ascii=False)
            ])
            content = output.getvalue()
            resp = make_response(content)
            resp.headers["Content-Type"] = "text/csv; charset=utf-8"
            resp.headers["Content-Disposition"] = f'attachment; filename="belge_{doc_id}.csv"'
            return resp

        if fmt == "md":
            content = (
                f"# Belge {data['id']}\n\n"
                f"- **Dosya:** {data['original_filename']}\n"
                f"- **Tür:** {data['mime_type']}\n"
                f"- **Boyut:** {data['file_size']} byte\n"
                f"- **Tarih:** {data['created_at']}\n\n"
                f"## Özet\n\n{data.get('summary') or ''}\n\n"
                f"## Çıkarılan Alanlar\n\n" +
                "\n".join(f"- **{k}:** {v}" for k, v in (data.get("extracted_fields") or {}).items()) +
                f"\n\n## Temizlenmiş Metin\n\n{data.get('cleaned_text') or ''}\n\n"
                f"## OCR Metni\n\n{data.get('ocr_text') or ''}\n"
            )
            resp = make_response(content)
            resp.headers["Content-Type"] = "text/markdown; charset=utf-8"
            resp.headers["Content-Disposition"] = f'attachment; filename="belge_{doc_id}.md"'
            return resp

        if fmt == "pdf":
            try:
                import fitz
                doc = fitz.open()
                page = doc.new_page(width=595, height=842)  # A4 210x297mm

                margin = 50
                y = 50

                def write_line(text, size=10, bold=False, gap=14):
                    nonlocal y
                    if y > 790:
                        page = doc.new_page(width=595, height=842)
                        y = 50
                    font = "hebo" if bold else "helv"
                    page.insert_text((margin, y), text, fontname=font, fontsize=size)
                    y += gap

                write_line("Belge OCR ve Akıllı Özetleme Çıktısı", size=14, bold=True, gap=20)
                write_line(f"ID: {data['id']}")
                write_line(f"Dosya: {data['original_filename']}")
                write_line(f"Tür: {data['mime_type']}")
                write_line(f"Boyut: {data['file_size']} byte")
                write_line(f"Tarih: {data['created_at']}", gap=18)

                write_line("ÖZET", size=12, bold=True, gap=10)
                for line in (data.get("summary") or "(yok)").splitlines():
                    write_line(line, size=10, gap=12)
                y += 4

                write_line("ÇIKARILAN ALANLAR", size=12, bold=True, gap=10)
                for k, v in (data.get("extracted_fields") or {}).items():
                    write_line(f"{k}: {v}", size=10, gap=11)
                y += 4

                write_line("TEMİZLENMİŞ METİN", size=12, bold=True, gap=10)
                for line in (data.get("cleaned_text") or "").splitlines():
                    write_line(line, size=9, gap=10)
                y += 4

                write_line("OCR METNİ", size=12, bold=True, gap=10)
                for line in (data.get("ocr_text") or "").splitlines():
                    write_line(line, size=9, gap=10)

                pdf_bytes = doc.write()
                doc.close()

                resp = make_response(pdf_bytes)
                resp.headers["Content-Type"] = "application/pdf"
                resp.headers["Content-Disposition"] = f'attachment; filename="belge_{doc_id}.pdf"'
                return resp
            except Exception as exc:
                logger.exception("PDF dışa aktarma hatası")
                return jsonify({"error": f"PDF dışa aktarma hatası: {str(exc)}"}), 500

        return jsonify({"error": "Desteklenmeyen format. csv, json, md veya pdf kullanın."}), 400
    except Exception as exc:
        logger.exception("Dışa aktarma hatası")
        return jsonify({"error": f"Dışa aktarma hatası: {str(exc)}"}), 500


@app.route("/api/export/excel", methods=["GET"])
def export_excel():
    try:
        import openpyxl
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
        from openpyxl.utils import get_column_letter

        mask = request.args.get("mask", "0") == "1"
        doc_id = request.args.get("doc_id", type=int)
        with get_db() as conn:
            if doc_id:
                rows = conn.execute(
                    """SELECT id, filename, original_filename, file_path, file_size, mime_type,
                              ocr_text, cleaned_text, summary, extracted_fields, created_at
                         FROM documents WHERE id = ? ORDER BY id ASC""",
                    (doc_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """SELECT id, filename, original_filename, file_path, file_size, mime_type,
                              ocr_text, cleaned_text, summary, extracted_fields, created_at
                         FROM documents ORDER BY id ASC"""
                ).fetchall()

        headers = ["ID", "Dosya Adı", "Belge Türü", "Kurum", "Tarih", "Çıkarılan Alanlar", "Özet"]
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Belgeler"
        ws.append(headers)

        header_font = Font(bold=True, color="FFFFFF", size=11)
        header_fill = PatternFill("solid", fgColor="0F172A")
        header_align = Alignment(horizontal="center", vertical="center", wrap_text=True)
        thin = Side(style="thin", color="E2E8F0")
        border = Border(left=thin, right=thin, top=thin, bottom=thin)

        for cell in ws[1]:
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = header_align
            cell.border = border
        ws.row_dimensions[1].height = 24

        data_rows = []
        for row in rows:
            data = _to_row_dict(row)
            if mask:
                data = _mask_export_data(data)

            fields = data.get("extracted_fields") or {}
            doc_type = _summary_value(data.get("summary") or "", "Belge Türü") or "Genel Belge"
            kurum = (
                fields.get("Kurum / Üniversite")
                or fields.get("Kurum")
                or _summary_value(data.get("summary") or "", "Kurum")
                or ""
            )
            data_rows.append([
                data["id"],
                data.get("original_filename") or "",
                doc_type,
                kurum,
                _excel_date(data.get("created_at")),
                _excel_field_text(fields),
                data.get("summary") or "",
            ])
            ws.append(data_rows[-1])

        for row_cells in ws.iter_rows(min_row=2, max_row=ws.max_row, max_col=len(headers)):
            for cell in row_cells:
                cell.alignment = Alignment(vertical="top", wrap_text=cell.column in (6, 7))
                cell.border = border
            if row_cells[0].row % 2 == 0:
                for cell in row_cells:
                    cell.fill = PatternFill("solid", fgColor="F8FAFC")

        for index, values in enumerate(zip(*data_rows), start=1):
            max_width = 80 if index == 7 else 60 if index == 6 else 40
            column_values = [headers[index - 1]] + list(values)
            ws.column_dimensions[get_column_letter(index)].width = _excel_column_width(
                column_values, max_width=max_width
            )

        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions

        buffer = io.BytesIO()
        wb.save(buffer)
        buffer.seek(0)

        resp = make_response(buffer.read())
        resp.headers["Content-Type"] = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        filename = f"belge_{doc_id}.xlsx" if doc_id else "belgeler.xlsx"
        resp.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
        return resp
    except Exception as exc:
        logger.exception("Excel dışa aktarma hatası")
        return jsonify({"error": f"Excel dışa aktarma hatası: {str(exc)}"}), 500


@app.route("/api/document/<int:doc_id>/preview", methods=["GET"])
def preview_document(doc_id):
    try:
        row = get_document_row(doc_id)
        if row is None:
            return jsonify({"error": "Belge bulunamadı."}), 404
        file_path = os.path.abspath(row["file_path"])
        if not os.path.exists(file_path):
            return jsonify({"error": "Dosya diskte bulunamadı."}), 404
        mimetype = row["mime_type"] or "application/octet-stream"
        response = send_file(
            file_path,
            mimetype=mimetype,
            as_attachment=False,
            download_name=row["original_filename"],
        )
        response.headers.pop("X-Frame-Options", None)
        return response
    except Exception as exc:
        logger.exception("Önizleme hatası")
        return jsonify({"error": f"Önizleme hatası: {str(exc)}"}), 500


@app.errorhandler(413)
def too_large(e):
    return jsonify({"error": "Dosya boyutu 15 MB limitini astı."}), 413


@app.errorhandler(404)
def not_found(e):
    return jsonify({"error": "İstenen kaynak bulunamadı."}), 404


@app.errorhandler(405)
def method_not_allowed(e):
    return jsonify({"error": "Yöntem izin verilmiyor."}), 405


@app.errorhandler(500)
def server_error(e):
    return jsonify({"error": "Sunucu hatası oluştu."}), 500


def cleanup_old_uploads(max_age_minutes=15):
    """15 dakikadan eski geçici yüklemeleri otomatik temizle (sadece CLOUD_MODE'da)."""
    if not (os.environ.get("CLOUD_MODE") == "1"):
        return
    try:
        cutoff = datetime.utcnow().timestamp() - (max_age_minutes * 60)
        for f in UPLOAD_FOLDER.glob("*"):
            if f.is_file() and f.stat().st_mtime < cutoff:
                try:
                    f.unlink()
                except Exception:
                    pass
        # DB'den de eski kayıtları temizle
        with get_db() as conn:
            old_rows = conn.execute(
                "SELECT id, file_path FROM documents WHERE created_at < ?",
                (datetime.utcfromtimestamp(cutoff).isoformat(),),
            ).fetchall()
            for r in old_rows:
                try:
                    if r["file_path"] and os.path.exists(r["file_path"]):
                        os.remove(r["file_path"])
                except Exception:
                    pass
                conn.execute("DELETE FROM documents WHERE id = ?", (r["id"],))
    except Exception as exc:
        logger.warning("Temizlik hatası: %s", exc)


@app.before_request
def _auto_cleanup():
    # Her istekte hafif temizlik (sadece cloud modda aktif)
    if os.environ.get("CLOUD_MODE") == "1":
        cleanup_old_uploads()
    """Başlangıçta boş OCR metni olan kayıtları yeniden işle."""
    try:
        with get_db() as conn:
            rows = conn.execute(
                """SELECT id, file_path, ocr_text FROM documents
                   WHERE ocr_text IS NULL OR ocr_text = '' OR summary = '' OR summary = 'Metin çıkarılamadı — OCR motoru kontrol edilmeli.'"""
            ).fetchall()
        if not rows:
            logger.info("Backfill: işlenecek boş kayıt yok.")
            return 0
        count = 0
        for row in rows:
            file_path = row["file_path"]
            if not os.path.exists(file_path):
                continue
            ext = os.path.splitext(file_path)[1].lstrip(".").lower()
            try:
                data = _process_file(file_path, ext)
                _update_text_and_summary(row["id"], data["ocr_text"])
                count += 1
            except Exception as exc:
                logger.warning("Backfill satır %s atlandı: %s", row["id"], exc)
        logger.info("Backfill: %d kayıt yeniden işlendi.", count)
        return count
    except Exception as exc:
        logger.exception("Backfill hatası")
        return 0


@app.route("/api/document/<int:doc_id>/redacted-pdf", methods=["GET"])
def redacted_pdf(doc_id):
    try:
        row = get_document_row(doc_id)
        if row is None:
            return jsonify({"error": "Belge bulunamadı."}), 404
        file_path = os.path.abspath(row["file_path"])
        if not os.path.exists(file_path):
            return jsonify({"error": "Dosya diskte bulunamadı."}), 404
        mime_lower = (row["mime_type"] or "").lower()
        if mime_lower not in ("application/pdf", "image/png", "image/jpeg", "image/jpg", "image/webp"):
            return jsonify({"error": "Sansürlü PDF yalnızca PDF ve görsel belgeler için desteklenir."}), 400

        extra_terms = [t.strip() for t in (request.args.get("extra_terms", "") or "").split(",") if t.strip()]

        # Image path
        if (row["mime_type"] or "").lower().startswith("image/"):
            from PIL import Image, ImageDraw
            img = Image.open(file_path).convert("RGB")
            # Use RapidOCR for word boxes (no Tesseract dependency)
            try:
                from rapidocr_onnxruntime import RapidOCR
                ocr = RapidOCR()
                result, _ = ocr(np.array(img))
            except Exception:
                result = None

            sensitive = set()
            words = [str(item[1]).strip() for item in (result or [])]
            full_text = " ".join(words)
            masked_text = kvkk_service.mask_text(full_text, mask_pii=True, use_ner=True)

            import difflib
            sm = difflib.SequenceMatcher(None, full_text, masked_text)
            for tag, i1, i2, j1, j2 in sm.get_opcodes():
                if tag in ("replace", "delete"):
                    chunk = full_text[i1:i2].strip()
                    for tok in _re.split(r"\s+", chunk):
                        tok = tok.strip(".,;:!?()[]{}\"'")
                        if len(tok) >= 4:
                            sensitive.add(tok.casefold())

            for pat in (SummaryService._TC_11_RE, SummaryService._PHONE_RE, SummaryService._IBAN_RE,
                        SummaryService._EMAIL_RE, SummaryService._DATE_RE, SummaryService._DATE_SIMPLE_RE,
                        SummaryService._YOK_BARKOD_RE):
                for m in pat.finditer(full_text):
                    if len(m.group(0)) >= 4:
                        sensitive.add(m.group(0).casefold())
            for m in _re.finditer(r"\d{10,}", full_text):
                sensitive.add(m.group(0).casefold())
            for et in extra_terms:
                if len(et) >= 4:
                    sensitive.add(et.casefold())
            extra_terms_cf = [et.casefold() for et in extra_terms if len(et) >= 4]

            draw = ImageDraw.Draw(img)
            if result:
                for item in result:
                    box = item[0]
                    text = str(item[1])
                    toks = [t.strip(".,;:!?()[]{}\"'") for t in text.split()]
                    if ("GIZLENDI" in kvkk_service.mask_text(text, mask_pii=True, use_ner=True).upper()) or \
                       any(t.casefold() in sensitive or any(et in t.casefold() for et in extra_terms_cf)
                           for t in toks if len(t) >= 4):
                        xs = [p[0] for p in box]
                        ys = [p[1] for p in box]
                        draw.rectangle([min(xs), min(ys), max(xs), max(ys)], fill=(0, 0, 0))

            buf = io.BytesIO()
            img.save(buf, format="PDF")
            buf.seek(0)
            from flask import send_file as _sf
            resp = _sf(buf, mimetype="application/pdf", as_attachment=True,
                       download_name=f"sansurlu_{row['original_filename']}.pdf")
            return resp

        ocr_text = row["ocr_text"] or ""
        masked_text = kvkk_service.mask_text(ocr_text, mask_pii=True, use_ner=True)

        doc = fitz.open(file_path)

        protected = {"T.C.", "KURUMU", "BAŞKANLIĞI", "ÜNİVERSİTESİ", "BELGESİ", "SİGORTALI", "BİLDİRGESİ",
                     "YÜKSEKÖĞRETİM", "KURULU", "ÖĞRENCİ", "ÖĞRETİM", "TURKIYE", "CUMHURIYETI"}

        sensitive = set()
        full_text = ""
        for page in doc:
            full_text += (page.get_text("text") or "") + "\n"

        # Turkish NER PER + LOC
        ner = _get_turkish_ner()
        if ner:
            tokenizer, model = ner
            import torch
            inputs = tokenizer(full_text, return_tensors="pt", truncation=True, max_length=512)
            with torch.no_grad():
                logits = model(**inputs).logits
            preds = logits.argmax(-1).squeeze().tolist()
            if isinstance(preds, int):
                preds = [preds]
            tokens = tokenizer.convert_ids_to_tokens(inputs["input_ids"].squeeze().tolist())
            current = []
            current_label = ""
            for tok, pred in zip(tokens, preds):
                label = model.config.id2label.get(pred, "")
                if label.startswith("B-PER") or label.startswith("I-PER") or label.startswith("B-LOC") or label.startswith("I-LOC"):
                    if current and not label.startswith(current_label[:2] + "-"):
                        name = tokenizer.convert_tokens_to_string(current).strip()
                        if name and name.upper() not in protected and len(name) >= 4:
                            sensitive.add(name)
                        current = []
                    current.append(tok)
                    current_label = label
                else:
                    if current:
                        name = tokenizer.convert_tokens_to_string(current).strip()
                        if name and name.upper() not in protected and len(name) >= 4:
                            sensitive.add(name)
                        current = []
                        current_label = ""
            if current:
                name = tokenizer.convert_tokens_to_string(current).strip()
                if name and name.upper() not in protected and len(name) >= 4:
                    sensitive.add(name)

        # Universal patterns
        for m in _re.finditer(r"\d{2}[./-]\d{2}[./-]\d{4}", full_text):
            if len(m.group(0)) >= 4:
                sensitive.add(m.group(0))
        for m in _re.finditer(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b", full_text):
            sensitive.add(m.group(0))
        for m in _re.finditer(r"05\d{9}", full_text):
            sensitive.add(m.group(0))
        for m in _re.finditer(r"\d{10,}", full_text):
            sensitive.add(m.group(0))
        for m in _re.finditer(r"\b[A-Z0-9]{14,20}\b", full_text):
            sensitive.add(m.group(0))

        # Split multi-word sensitive into individual words too
        words_set = set()
        for w in sensitive:
            for part in _re.split(r"\s+", w):
                part = part.strip(".,;:!?")
                if len(part) >= 4:
                    words_set.add(part)
        sensitive = sensitive | words_set
        # filter short
        # Tek kaynak: SummaryService.mask_text sonuçlarına göre hassas terimleri belirle
        for page in doc:
            for w in page.get_text("words"):
                word = w[4].strip(".,;:!?()[]{}\"'")
                if len(word) < 4:
                    continue
                masked = kvkk_service.mask_text(word, mask_pii=True, use_ner=False)
                if masked != word and "GIZLENDI" in masked.upper():
                    sensitive.add(word)
            for line in (page.get_text("text") or "").splitlines():
                masked_line = kvkk_service.mask_text(line, mask_pii=True, use_ner=True)
                if masked_line != line and "GIZLENDI" in masked_line.upper():
                    for tok in _re.split(r"\s+", line):
                        tok = tok.strip(".,;:!?()[]{}\"'")
                        if len(tok) >= 4:
                            sensitive.add(tok)

        sensitive = {w for w in sensitive if len(w) >= 4}
        sensitive_cf = {w.casefold() for w in sensitive}
        for et in extra_terms:
            if len(et) >= 4:
                sensitive.add(et)
                sensitive_cf.add(et.casefold())
        extra_terms_cf = [et.casefold() for et in extra_terms if len(et) >= 4]

        for page in doc:
            page_words = page.get_text("words")
            for w in page_words:
                x0, y0, x1, y1, text = w[0], w[1], w[2], w[3], w[4]
                clean = text.strip(".,;:!?()[]{}\"'")
                if clean.casefold() in sensitive_cf or any(et in clean.casefold() for et in extra_terms_cf):
                    page.add_redact_annot(fitz.Rect(x0, y0, x1, y1), fill=(0, 0, 0))

            # Adjacent single-digit boxes (TCKN / sicil)
            digits = [w for w in page_words if w[4].isdigit() and len(w[4]) == 1]
            digits.sort(key=lambda d: (round(d[1]), d[0]))
            groups = []
            for d in digits:
                placed = False
                for g in groups:
                    if abs(g[0][1] - d[1]) < 5:
                        g.append(d)
                        placed = True
                        break
                if not placed:
                    groups.append([d])
            for g in groups:
                if len(g) >= 10:
                    x0 = min(d[0] for d in g)
                    y0 = min(d[1] for d in g)
                    x1 = max(d[2] for d in g)
                    y1 = max(d[3] for d in g)
                    page.add_redact_annot(fitz.Rect(x0, y0, x1, y1), fill=(0, 0, 0))

            page.apply_redactions()

        buf = io.BytesIO()
        doc.save(buf, garbage=4, deflate=True)
        doc.close()
        buf.seek(0)
        from flask import send_file as _sf
        resp = _sf(buf, mimetype="application/pdf", as_attachment=True,
                   download_name=f"sansurlu_{row['original_filename']}")
        return resp
    except Exception as exc:
        logger.exception("Sansürlü PDF hatası")
        return jsonify({"error": f"Sansürlü PDF hatası: {str(exc)}"}), 500
@app.route("/google9503c623aa7875cc.html")
def google_verify():
    return "google-site-verification: google9503c623aa7875cc.html", 200, {"Content-Type": "text/html; charset=utf-8"}


if __name__ == "__main__":
    init_db()
    backfill_empty()
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=True)

import os
import sqlite3
import tempfile
import unittest

import app as app_module


def _make_temp_db():
    """Create an isolated temp documents.db and point app.DB_PATH at it."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    app_module.DB_PATH = path
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """CREATE TABLE IF NOT EXISTS documents (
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
            created_at TEXT NOT NULL,
            doc_type TEXT,
            search_text TEXT,
            search_text_masked TEXT
        )"""
    )
    conn.commit()
    return path


class MultiWordSearchTests(unittest.TestCase):
    def setUp(self):
        self.path = _make_temp_db()
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row

    def _insert(self, original_filename, summary, cleaned_text, doc_type="Genel Belge"):
        st = " ".join([
            app_module._normalize_search_text(original_filename),
            app_module._normalize_search_text(doc_type),
            app_module._normalize_search_text(cleaned_text),
            app_module._normalize_search_text(summary),
        ])
        cur = self.conn.execute(
            """INSERT INTO documents
               (filename, original_filename, file_path, file_size, mime_type, ocr_text, cleaned_text, summary, extracted_fields, created_at, doc_type, search_text)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            ("f.pdf", original_filename, "f.pdf", 100, "application/pdf", "", cleaned_text, summary,
             "{}", "2026-01-01T00:00:00", doc_type, st),
        )
        self.conn.commit()
        return cur.lastrowid

    def tearDown(self):
        self.conn.close()
        try:
            os.remove(self.path)
        except OSError:
            pass

    def test_multi_word_underscore_and_turkish(self):
        doc_id = self._insert("Ufuk_Ceylan_Ise_Giris.pdf", "Iş Giriş Belgesi", "deneme metin")
        client = app_module.app.test_client()
        res = client.get("/api/documents?q=ufuk ceylan ise giris")
        docs = res.get_json().get("documents", [])
        ids = [d["id"] for d in docs]
        self.assertIn(doc_id, ids)

    def test_multi_word_requires_all_tokens(self):
        doc_id = self._insert("Sadece_Belge.pdf", "Fatura", "fatura metni")
        client = app_module.app.test_client()
        res = client.get("/api/documents?q=ufuk ceylan ise giris")
        ids = [d["id"] for d in res.get_json().get("documents", [])]
        self.assertNotIn(doc_id, ids)


if __name__ == "__main__":
    unittest.main()
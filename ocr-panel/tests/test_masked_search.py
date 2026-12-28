import os
import sqlite3
import tempfile
import unittest

import app as app_module


def _make_temp_db():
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


class MaskedSearchPrivacyTests(unittest.TestCase):
    def setUp(self):
        self.path = _make_temp_db()
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row

    def tearDown(self):
        self.conn.close()
        try:
            os.remove(self.path)
        except OSError:
            pass

    def test_masked_search_excludes_raw_pii(self):
        self.conn.execute("DELETE FROM documents WHERE original_filename = 'temiz_belge.pdf'")
        self.conn.commit()
        token = "05321234567"
        st_masked = app_module._build_search_text(
            "temiz_belge.pdf", "Fatura",
            f"cleaned {token}", f"summary {token}",
            mask_pii=True,
        )
        st_raw = app_module._build_search_text(
            "temiz_belge.pdf", "Fatura",
            f"cleaned {token}", f"summary {token}",
            mask_pii=False,
        )
        cur = self.conn.execute(
            """INSERT INTO documents
               (filename, original_filename, file_path, file_size, mime_type, ocr_text, cleaned_text, summary, extracted_fields, created_at, doc_type, search_text, search_text_masked)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            ("t.pdf", "temiz_belge.pdf", "t.pdf", 1, "application/pdf", "", f"cleaned {token}", f"summary {token}",
             "{}", "2026-01-01T00:00:00", "Fatura", st_raw, st_masked),
        )
        doc_id = cur.lastrowid
        self.conn.commit()
        try:
            c = app_module.app.test_client()
            masked = c.get(f"/api/documents?q={token}&mask=1").get_json()["count"]
            unmasked = c.get(f"/api/documents?q={token}").get_json()["count"]
            self.assertEqual(masked, 0, "MASKED search leaked raw PII")
            self.assertEqual(unmasked, 1, "unmasked search failed")
        finally:
            self.conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
            self.conn.commit()


if __name__ == "__main__":
    unittest.main()
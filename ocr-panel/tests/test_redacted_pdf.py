import io
import unittest

import app as app_module


class RedactedPdfTests(unittest.TestCase):
    def setUp(self):
        app_module.DB_PATH = app_module.BASE_DIR / "documents.db"

    def test_redacted_pdf_returns_pdf(self):
        client = app_module.app.test_client()
        resp = client.get("/api/document/62/redacted-pdf")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.mimetype, "application/pdf")
        self.assertTrue(resp.data.startswith(b"%PDF-"))


if __name__ == "__main__":
    unittest.main()
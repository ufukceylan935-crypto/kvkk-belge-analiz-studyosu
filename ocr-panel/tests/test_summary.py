import unittest

from services.summary_service import SummaryService


SAMPLE = """YÜKSEKÖĞRETİM KURULU BAŞKANLIĞI
17.12.2026
ÖĞRENCİ BELGESİ
Adı / Soyadı
UFUK CEYLAN
Anne Adı
SELİME
Baba Adı
ÜMİT
Doğum Tarihi / Uyruğu
Kayıt Tarihi
Eğitim Türü / Öğrenim Süresi
25.03.2003 / TÜRKİYE CUMHURİYETİ
22.08.2022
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
Yukarıda kimlik bilgileri yer alan Ufuk Ceylan isimli kişinin Giresun Üniversitesi tarafından
yukarıda belirtilen programın kayıtlı öğrencisi olduğu bildirilmiştir.
"""


class TestStructuredSummary(unittest.TestCase):
    def setUp(self):
        self.svc = SummaryService()

    def test_fields_extracted(self):
        fields = self.svc._postprocess_fields(self.svc._extract_fields(SAMPLE))
        self.assertEqual(fields.get("Adı / Soyadı"), "UFUK CEYLAN")
        self.assertEqual(fields.get("Anne Adı"), "SELİME")
        self.assertEqual(fields.get("Baba Adı"), "ÜMİT")
        self.assertEqual(fields.get("Doğum Tarihi"), "25.03.2003")
        self.assertEqual(fields.get("Kayıt Tarihi"), "22.08.2022")
        self.assertEqual(fields.get("T.C. Kimlik No"), "40231521424")
        self.assertEqual(fields.get("Sınıf"), "2. SINIF")
        self.assertEqual(fields.get("Uyruk"), "TÜRKİYE CUMHURİYETİ")
        self.assertEqual(fields.get("Kurum / Üniversite"), "GİRESUN ÜNİVERSİTESİ")
        self.assertIn("GİRESUN", fields.get("Program / Bölüm", ""))

    def test_summary_has_sections_and_first_word_not_colon(self):
        summary, _ = self.svc.summarize(SAMPLE, mask_pii=False)
        self.assertTrue(summary.startswith("Belge Türü:"))
        self.assertIn("Amaç:", summary)
        self.assertIn("Anahtar Bilgiler:", summary)
        self.assertNotEqual(summary.split(" ")[0], ":")

    def test_masked_summary_hides_pii_keeps_institution(self):
        masked, masked_fields = self.svc.summarize(SAMPLE, mask_pii=True)
        for raw in ("UFUK CEYLAN", "SELİME", "ÜMİT", "40231521424",
                    "25.03.2003", "22.08.2022", "TÜRKİYE CUMHURİYETİ"):
            self.assertNotIn(raw, masked)
        self.assertIn("Giresun Üniversitesi", masked)
        self.assertNotIn("\x00", masked)
        self.assertEqual(masked_fields.get("Uyruk"), "[UYRUK GIZLENDI]")
        self.assertEqual(masked_fields.get("T.C. Kimlik No"), "[GIZLENDI]")

    def test_mask_fields_always_masks_uyruk(self):
        fields = {"Uyruk": "TÜRKİYE CUMHURİYETİ", "Sınıf": "2. SINIF"}
        masked = SummaryService.mask_fields(fields, mask_pii=True)
        self.assertEqual(masked["Uyruk"], "[UYRUK GIZLENDI]")
        self.assertEqual(masked["Sınıf"], "2. SINIF")

    def test_empty_text(self):
        summary, fields = self.svc.summarize("   ", mask_pii=True)
        self.assertEqual(fields, {})
        self.assertTrue(summary)

    def test_no_garbage_label_values(self):
        fields = self.svc._postprocess_fields(self.svc._extract_fields(SAMPLE))
        for label, value in fields.items():
            self.assertFalse(
                self.svc._is_label_like(value),
                f"{label} değeri etiket gibi: {value!r}",
            )


if __name__ == "__main__":
    unittest.main()
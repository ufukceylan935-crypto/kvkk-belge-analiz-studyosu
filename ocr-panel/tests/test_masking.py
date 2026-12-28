import unittest
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.summary_service import SummaryService
from services.cleaner_service import CleanerService


class TestMasking(unittest.TestCase):
    def setUp(self):
        self.service = SummaryService()
        self.cleaner = CleanerService()

    def test_ufuk_ceylan_masked(self):
        text = "Adı: UFUK CEYLAN"
        masked = self.service.mask_text(text, mask_pii=True)
        self.assertNotIn("UFUK CEYLAN", masked)
        self.assertIn("[AD SOYAD GIZLENDI]", masked)

    def test_yokogmusl7se0ru30h_not_broken(self):
        """YOK barkodu her zaman maskelenir (etiketsiz olsa bile)."""
        text = "Kod: YOKOGMUSL7SE0RU30H"
        masked = self.service.mask_text(text, mask_pii=True)
        self.assertIn("[GIZLENDI]", masked)

    def test_teknoloji_ve_https_not_split(self):
        text = "TEKNOLOJİLERİ https://example.com"
        masked = self.service.mask_text(text, mask_pii=True)
        self.assertIn("TEKNOLOJİLERİ", masked)
        self.assertIn("https://", masked)

    def test_standalone_colon_lines_cleaned(self):
        text = "Merhaba\n:\nDünya"
        cleaned = self.cleaner.clean(text)
        lines = [l for l in cleaned.split("\n") if l.strip()]
        self.assertNotIn(":", lines)

    def test_yok_regression_masking(self):
        text = """TC Kimlik No: 12345678901
Doğum Tarihi: 01.01.1990
Anne Adı: SELİME
Baba Adı: ÜMİT
Adı Soyadı: Ufuk Ceylan
Barkod: YOKOGMUSL7SE0RU30H
Doğrulama: https://yonetim.yok.gov.tr/dogrulama/12345
"""
        masked = self.service.mask_text(text, mask_pii=True)
        self.assertNotIn("12345678901", masked)
        self.assertIn("[GIZLENDI]", masked)
        self.assertNotIn("01.01.1990", masked)
        self.assertIn("[TARIH GIZLENDI]", masked)
        self.assertNotIn("SELİME", masked)
        self.assertNotIn("ÜMİT", masked)
        self.assertIn("[AD SOYAD GIZLENDI]", masked)
        self.assertNotIn("Ufuk Ceylan", masked)
        self.assertNotIn("[GIZLENDI]: [GIZLENDI]", masked)
        self.assertNotIn("[AD [", masked)
        self.assertIn("[GIZLENDI]", masked)
        self.assertIn("https://yonetim.yok.gov.tr/dogrulama/12345", masked)

    def test_url_not_masked_as_barcode(self):
        text = "Doğrulama: https://yonetim.yok.gov.tr/barkod/dogrulama/12345"
        masked = self.service.mask_text(text, mask_pii=True)
        self.assertIn("https://yonetim.yok.gov.tr/barkod/dogrulama/12345", masked)

    def test_double_star_lines_cleaned(self):
        text = "Merhaba\n**\nDünya"
        cleaned = self.cleaner.clean(text)
        lines = [l for l in cleaned.split("\n") if l.strip()]
        self.assertNotIn("**", lines)

    def test_yok_ogrenci_belgesi_masking(self):
        text = "YOKOGMUSL7SE0RU30H\nANKARA\nT.C.\nYÜKSEKÖĞRETİM KURULU BAŞKANLIĞI\n17.12.2026\nÖĞRENCİ BELGESİ\nAdı / Soyadı\nUFUK CEYLAN\nAnne Adı\nSELİME\nÜMİT\nBaba Adı\nDoğum Tarihi / Uyruğu\nKayıt Tarihi\nEğitim Türü / Öğrenim Süresi\n25.03.2003 / TÜRKİYE CUMHURİYETİ\n22.08.2022\nİKİNCİ ÖĞRETİM / 2\n40231521424\nT.C. Kimlik No\nİLGİLİ MAKAMA\n:\n:\n:\n:\n:\n:\n:\n: AKTİF ÖĞRENCİ\nÖğrencilik Durumu\nSınıf\n: 2. SINIF\nProgram\nGİRESUN ÜNİVERSİTESİ/TEKNİK BİLİMLER MESLEK\nYÜKSEKOKULU/BİLGİSAYAR TEKNOLOJİLERİ BÖLÜMÜ/BİLGİSAYAR\nPROGRAMCILIĞI PR. (İÖ)/\n:\nYukarıda kimlik bilgileri yer alan Ufuk Ceylan isimli kişinin Giresun Üniversitesi tarafından yukarıda belirtilen programın\nkayıtlı öğrencisi olduğu bildirilmiştir.\n* Öğrenciye ait bilgiler ilgili yükseköğretim kurumunun öğrenci işlerinden sorumlu biriminin 17.09.2026 itibariyle gönderdiği\nveriden derlenmiştir.\n** Yukarıdaki yazılı bilgilere ilişkin tereddüt yaşanması halinde ilgili yükseköğretim kurumunun öğrenci işlerinden sorumlu\nbirimine başvurulması gerekmektedir.\nBu belgenin doğruluğunu barkod numarası ile https://www.turkiye.gov.tr/belge-dogrulama\nadresinden, mobil cihazlarınıza yükleyeceğiniz e-Devlet Kapısına ait Barkodlu Belge Doğrulama\nveya YÖK Mobil uygulaması vasıtası ile yandaki karekod okutularak kontrol edilebilir."
        masked = self.service.mask_text(text, mask_pii=True)
        self.assertNotIn("[[", masked)
        self.assertNotIn("]]", masked)
        self.assertNotIn("ÜMİT", masked)
        self.assertIn("[AD SOYAD GIZLENDI]", masked)
        self.assertNotIn("YOKOGMUSL7SE0RU30H", masked)
        self.assertIn("[GIZLENDI]", masked)
        self.assertIn("GİRESUN ÜNİVERSİTESİ", masked)
        self.assertIn("https://www.turkiye.gov.tr/belge-dogrulama", masked)
        self.assertIn("Adı / Soyadı", masked)
        self.assertIn("Anne Adı", masked)
        self.assertIn("Baba Adı", masked)
        self.assertIn("T.C. Kimlik No", masked)
        summary, fields = self.service.summarize(text, mask_pii=True)
        self.assertNotIn("YOKOGMUSL7SE0RU30H", summary)
        self.assertNotIn(":", summary.split(" ")[0] if summary else "")

    def test_rule1_long_number_before_phone(self):
        # 13 haneli sayı telefon regex'i'nden önce tamamen maskelenmeli
        text = "Sicil No: 1234567890123"
        masked = self.service.mask_text(text, mask_pii=True)
        self.assertNotIn("1234567890123", masked)
        self.assertIn("[SICIL/DOSYA NO GIZLENDI]", masked)
        # Telefon parçası kalmamalı
        self.assertNotIn("[TELEFON GIZLENDI]", masked)

    def test_rule2_digit_block(self):
        # 10+ tek basamaklı satır tek etikete daralmalı
        digits = "\n".join([str(i % 10) for i in range(12)])
        text = "Baslangic\n" + digits + "\nBitis"
        masked = self.service.mask_text(text, mask_pii=True)
        self.assertIn("[TCKN / NUMARA GIZLENDI]", masked)
        self.assertNotIn("\n1\n2\n3\n4\n5\n6\n7\n8\n9\n0\n1\n2\n", masked)

    def test_rule3_address_keyword(self):
        # Mahalle/Cadde/NO: içeren satır adres olarak maskelenir
        text = "Adres: Mahalle Cadde No: 5"
        masked = self.service.mask_text(text, mask_pii=True)
        self.assertIn("[ACIK ADRES GIZLENDI]", masked)
        # Kimlik/belge etiketli satır adres olarak maskelenmez
        text2 = "T.C. Kimlik No: 12345678901"
        masked2 = self.service.mask_text(text2, mask_pii=True)
        self.assertIn("T.C. Kimlik No", masked2)
        self.assertNotIn("[ACIK ADRES GIZLENDI]", masked2)

    def test_rule4_standalone_caps(self):
        # Korunmayan tek başına büyük harfli kelime isim olarak maskelenir
        text = "Merhaba\nUFUK\nDünya"
        masked = self.service.mask_text(text, mask_pii=True)
        self.assertNotIn("UFUK", masked)
        self.assertIn("[AD SOYAD GIZLENDI]", masked)
        # Korumalı kelime maskelenmez
        text2 = "AKTİF\nDURUM\nPROGRAM"
        masked2 = self.service.mask_text(text2, mask_pii=True)
        self.assertIn("AKTİF", masked2)
        self.assertIn("DURUM", masked2)
        self.assertIn("PROGRAM", masked2)


    def test_rule2_digit_block_newline_separates_next_line(self):
        # Rakam bloğundan sonra gelen isim satırı birleşmez ve ayrı yakalanır
        digits = "\n".join([str(i % 10) for i in range(10)])
        text = digits + "\nUFUK"
        masked = self.service.mask_text(text, mask_pii=True)
        self.assertNotIn("[TCKN / NUMARA GIZLENDI]UFUK", masked)
        self.assertIn("[TCKN / NUMARA GIZLENDI]", masked)
        self.assertNotIn("UFUK", masked)
        self.assertIn("[AD SOYAD GIZLENDI]", masked)

    def test_rule2_digit_block_no_dangling_digit(self):
        # '00' gibi iki haneli satır bloğun başında kalmasın, etikete yapışmasın
        text = "00\n" + "\n".join(["1", "2", "3", "4", "5", "6", "7", "8", "9", "0"]) + "\nUFUK"
        masked = self.service.mask_text(text, mask_pii=True)
        self.assertNotRegex(masked, r"\d\[TCKN / NUMARA GIZLENDI\]")
        self.assertNotRegex(masked, r"\[TCKN / NUMARA GIZLENDI\]\d")
        self.assertIn("[TCKN / NUMARA GIZLENDI]", masked)

    def test_rule4_multiword_caps_name(self):
        # En az 2 kelimeli, tamamı büyük harfli OCR kaynaklı isim maskelenir
        text = "AHMET HAKA N ÖZCAN"
        masked = self.service.mask_text(text, mask_pii=True)
        self.assertNotIn("AHMET HAKA N ÖZCAN", masked)
        self.assertIn("[AD SOYAD GIZLENDI]", masked)

    def test_rule4_multiword_caps_protected_not_masked(self):
        # Korunması gereken alan etiketleri maskelenmez
        text = "OGRENIM SURESI"
        masked = self.service.mask_text(text, mask_pii=True)
        self.assertIn("OGRENIM SURESI", masked)
        self.assertNotIn("[AD SOYAD GIZLENDI]", masked)


if __name__ == "__main__":
    unittest.main()

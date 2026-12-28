import re

from services.summary_service import SummaryService


class CleanerService:
    # Tek başına duran gürültü satırları: ":" , "**" ve benzerleri
    _NOISE_LINE_RE = re.compile(r"^[: \-*._]{1,5}$")

    # Tek harfli satırlar (OCR paraziti) - harf veya tek basamaklı rakam
    _SINGLE_LETTER_RE = re.compile(r"^[A-Za-zĞÜŞİÖÇİğüşıöç0-9]$")
    _SINGLE_DIGIT_RE = re.compile(r"^\d$")

    # Sadece sembol kalıntıları (OCR paraziti)
    _SYMBOL_RESIDUE_RE = re.compile(r"^[^\w\s]{1,10}$")

    # Anlamsız kısa rakam kalıntıları (izole 1-3 haneli sayılar)
    _MEANINGLESS_SHORT_NUM_RE = re.compile(r"^\d{1,3}$")

    # Maske etiketleri asla değiştirilmez/ birleştirilmez
    _MASK_TAG_MARKER = "GIZLENDI"

    # Kısa etiket satırlarını paragraf içine katmamak için anahtar sözcükler
    _LABEL_KEYWORD_RE = re.compile(
        r"\b(adı|soyadı|adi|soyadi|anne|baba|anneadı|babaadı|anne adi|baba adi"
        r"|tc|t\.?c\.?|kimlik|doğum|dogum|uyruk"
        r"|kurum|üniversite|universite|okul|meslek|bölüm|bolum|program"
        r"|sınıf|sinif|durum|status|belge no|no|kod|tutar|ücret|ucret"
        r"|fiyat|miktar|kayıt tarihi|kayit tarihi|belge tarihi|ad soyad|ad/soyad"
        r"|ad\s*soyad|ogrenci|öğrenci|ögrenci|egitim|eğitim|ögrenim|öğrenim"
        r"|süre|sure|tür|tur|ilgi|makama|grup|branş|brans|şube|sube)\b",
        re.IGNORECASE,
    )

    # Anahtar-değer desenleri (Türkçe anahtarlar)
    _KV_PATTERNS = [
        re.compile(r"^(?P<key>[A-Za-zĞÜŞİÖÇğüşıöç .]{2,40})\s*[:\-]\s*(?P<value>.{1,80})\s*$", re.IGNORECASE),
        re.compile(r"^(?P<key>[A-Za-zĞÜŞİÖÇğüşıöç .]{2,40})\s+(?P<value>[A-Za-z0-9ĞÜŞİÖÇğüşıöç ./-]{1,80})\s*$", re.IGNORECASE),
    ]

    def __init__(self):
        self.mask_pii = False

    # ------------------------------------------------------------------
    # Yardımcılar
    # ------------------------------------------------------------------
    def _is_mask_tag(self, line):
        return self._MASK_TAG_MARKER in line

    def _is_breaker(self, line):
        """Paragraf birleştirmeye katılmayacak (ayrı satırda kalacak) satır mı?
        Maske etiketleri, anahtar-değer satırları ve rakam içeren satırlar korunur."""
        if self._is_mask_tag(line):
            return True
        if ":" in line:
            return True
        if re.search(r"\d", line):
            return True
        if self._LABEL_KEYWORD_RE.search(line) and len(line) <= 60:
            return True
        return False

    def _is_joinable_prose(self, line):
        """Paragraf içine birleştirilebilir prosa satırı mı? (rakam/etiket yok, uzun veya cümle sonlu)"""
        if self._is_breaker(line):
            return False
        return len(line) >= 50 or re.search(r"[.!?…:]$", line) is not None

    def _process_digits(self, lines):
        """İzole tek hane satırlarını (kalıntı) at; diğer rakam satırlarını DOKUNMA
        (dikey bloklar masking için korunur, birleştirilmez)."""
        result = []
        i = 0
        n = len(lines)
        while i < n:
            if self._SINGLE_DIGIT_RE.match(lines[i]):
                j = i
                while j < n and self._SINGLE_DIGIT_RE.match(lines[j]):
                    j += 1
                if j - i == 1:
                    pass  # izole tek rakam = dağınık kalıntı -> at
                else:
                    result.extend(lines[i:j])  # blok dikey kalır (maske bunu tanır)
                i = j
            else:
                result.append(lines[i])
                i += 1
        return result

    def _assemble_paragraphs(self, lines):
        """Yalnızca prosa satırlarını paragrafla birleştir.
        Etiket/anahtar-değer/rakam satırları ayrı kalır (NER ve maske bütünlüğü korunur)."""
        blocks = []  # (is_breaker, text)
        buf = []

        def flush():
            if buf:
                blocks.append((False, " ".join(buf)))
                buf.clear()

        for line in lines:
            if self._is_joinable_prose(line):
                buf.append(line)
            else:
                flush()
                blocks.append((True, line))
        flush()

        out = []
        for idx, (is_breaker, text) in enumerate(blocks):
            if idx > 0:
                prev_is_breaker = blocks[idx - 1][0]
                # İki prosa bloğu arasında boş satır
                if (not is_breaker) and (not prev_is_breaker):
                    out.append("")
            out.append(text)
        return "\n".join(out)

    # ------------------------------------------------------------------
    # Ana temizleme
    # ------------------------------------------------------------------
    def clean(self, text):
        if not text:
            return ""

        text = text.replace("\r\n", "\n").replace("\r", "\n")
        raw_lines = text.split("\n")

        # 1. Satır bazında: kırp, boşlukları daralt, gürültü ve tek harfli/rakam/sembol at
        lines = []
        for raw_line in raw_lines:
            line = re.sub(r"[ \t]+", " ", raw_line).strip()
            if not line:
                continue
            # Maske etiketlerine kesinlikle dokunma
            if self._is_mask_tag(line):
                lines.append(line)
                continue
            if self._NOISE_LINE_RE.match(line):
                continue
            if self._SINGLE_LETTER_RE.match(line):
                continue
            if self._SYMBOL_RESIDUE_RE.match(line):
                continue
            if self._MEANINGLESS_SHORT_NUM_RE.match(line):
                continue
            lines.append(line)

        # 2. İzole tek rakam kalıntılarını at (diğer rakam satırları korunur)
        lines = self._process_digits(lines)

        # 3. Prosatı paragrafa birleştir (etiket/rakam satırları ayrı)
        text = self._assemble_paragraphs(lines)

        # 4. Fazla boş satır ve boşlukları toparla
        text = re.sub(r"\n{3,}", "\n\n", text)
        text = re.sub(r"[ \t]{2,}", " ", text)
        text = re.sub(r"\n[ \t]*\n", "\n\n", text)

        return text.strip()

    def extract_fields(self, text, mask_pii=False):
        """'Anahtar : Değer' satırlarını ve bilinen etiketleri düzenli çiftlere dönüştürür.
        mask_pii=True olduğunda değerler PII-maskelenir."""
        self.mask_pii = mask_pii
        fields = {}
        if not text:
            return fields

        # 1. Satır tabanlı anahtar-değer
        for line in text.split("\n"):
            line = line.strip()
            if not line:
                continue
            for pat in self._KV_PATTERNS:
                m = pat.match(line)
                if m:
                    key = m.group("key").strip(" :\t-.")
                    val = m.group("value").strip(" :\t-.")
                    if key and val and key.lower() not in fields:
                        fields[key] = val
                    break

        # 2. Birleştirilmiş paragraflar için tam metin araması (bilinen etiketler)
        whole = re.sub(r"[ \t]+", " ", text)
        for k, v in self._extract_labels_whole(whole).items():
            fields.setdefault(k, v)

        if self.mask_pii:
            fields = {k: SummaryService.mask_text(v, mask_pii=True) for k, v in fields.items()}
        return fields

    def _extract_labels_whole(self, text):
        """Birleştirilmiş metinde bilinen etiketlerin değerini çıkar
        ('Etiket: değer' veya 'Etiket' + sonraki satır)."""
        labels = [
            ("Adı Soyadı", r"ad\s*/\s*soyadı|ad\s*soyadı|adi\s*/\s*soyadi|adi\s*soyadi"),
            ("Anne Adı", r"anne\s+(?:adı|adi)"),
            ("Baba Adı", r"baba\s+(?:adı|adi)"),
            ("TC Kimlik No", r"t\.?\s*c\.?\s*kimlik(?:\s*no)?|kimlik\s*no"),
            ("Doğum Tarihi", r"doğum\s*tarihi|dogum\s*tarihi"),
            ("Uyruk", r"uyruk"),
            ("Kurum", r"kurum(?:\s*adı)?|üniversite|okul"),
            ("Meslek / Bölüm", r"meslek|bölüm|program"),
            ("Sınıf", r"sınıf|sinif"),
            ("Durum", r"durum|status"),
            ("Belge No", r"belge\s*no"),
        ]
        result = {}
        for label, pat in labels:
            grouped = r"(" + pat + r")"
            m = re.search(grouped + r"[^\n]{0,4}?[:\-]\s*([^\n]{1,120})", text, re.IGNORECASE)
            if not m:
                m = re.search(grouped + r"[^\n]{0,4}?\n[ \t]*([^\n]{1,120})", text, re.IGNORECASE)
            if m:
                val = m.group(1).strip(" :\t-.")
                if val:
                    result[label] = val[:120]
        return result
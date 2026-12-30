import logging
import os
import re

_CLOUD_MODE = os.environ.get("CLOUD_MODE") == "1"

logger = logging.getLogger("summary_service")


# Türkçe karakterleri ASCII benzeriyle sabitle (koruma listesi karşılaştırması için)
_TR_TRANS = str.maketrans({
    "İ": "I", "ı": "I", "Ğ": "G", "ğ": "G", "Ü": "U", "ü": "U",
    "Ş": "S", "ş": "S", "Ö": "O", "ö": "O", "Ç": "C", "ç": "C",
})


def _fold(s):
    """İsim/koruma karşılaştırması için Türkçe karakterleri normalize et."""
    return s.translate(_TR_TRANS).upper()


# Tablo/boşluktan kopmuş isim parçası olarak maskelenMEMESİ gereken
# yaygın kurum/kelime/kişi-dışı token'lar (büyük harfe çevrilmiş, fold'lanmış).
_PROTECTED_CAPS = frozenset(
    fold
    for fold in (
        # kurum / başlık / form alanları
        "UNIVERSITE", "BOLUM", "FAKULTE", "MESLEK", "YUKSEKOKULU", "DEVLET",
        "KAPISINA", "BARKODLU", "BELGE", "DOGRULAMA", "TURKIYE", "CUMHURİYET",
        "CUMHURİYETİ", "ANKARA", "GIRESUN", "YUKSEKOGRETIM", "BASKANLIK", "KAMU",
        "TC", "NO", "IO", "PR", "KIMLIK", "NUMARA", "KOD", "OGRENCI", "EGITIM",
        "TUR", "OGRENIM", "SURE", "IKINCI", "BIRINCI", "OGRETIM", "ILGI", "MAKAMA",
        "OGRENCILIK", "DURUM", "SINIF", "PROGRAM", "ODEME", "TARIH", "TUR",
        "GENEL", "OZET", "ALT", "UST", "AYRI", "AD", "SOYAD", "ADIN", "SOYADIN",
        # yaygın Türkçe kelimeler / durum / evet-hayır
        "EVET", "HAYIR", "TANIMSIZ", "YOK", "VAR", "BU", "SU", "O", "BEN", "SEN",
        "SIZ", "DEGIL", "ONAYSA", "AKTIF", "PASIF", "KAYITLI", "KAYITSIZ", "SIHIRLI",
        "GIZLI", "ACIK", "CAPAK", "GERCEK", "OGRENCIBELGESI", "BASVURU", "DASIGILMA",
        # ülke / şehir (tek başına büyük harfle geçse bile isim sayılmaz)
        "ALMATY", "ANKARA", "IZMIR", "BURSA", "ISTANBUL", "ADANA", "ANTALYA",
        "CONYA", "KAYSERI", "MERSIN", "DIYARBAKIR", "SANLIURFA", "TRABZON",
        "SAMSUN", "ORDU", "ERZURUM", "VAN", "AGRI", "KARS", "BERLIN", "WIEN",
        "ROME", "MADRID", "DUBLIN", "LEHİYE", "TURKIYE CUMHURIYETI", "CUMHURIYET",
    )
)


# Singleton Turkish NER model (yüklendiğinde hafızada tutulur, tekrar yüklenmez)
_TURKISH_NER = None


def _get_turkish_ner():
    """HuggingFace Turkish NER modelini singleton olarak yükle ve döndür.

    Pipeline API'si yerine doğrudan model/tokenizer kullanılır ki torchvision
    bağımlılığına girmeden (nms operator hatası) çalışsın.
    """
    global _TURKISH_NER
    if _TURKISH_NER is not None:
        return _TURKISH_NER
    try:
        import torch
        from transformers import AutoTokenizer, AutoModelForTokenClassification
        model_name = "savasy/bert-base-turkish-ner-cased"
        tokenizer = AutoTokenizer.from_pretrained(model_name)
        model = AutoModelForTokenClassification.from_pretrained(model_name)
        model.eval()
        _TURKISH_NER = (tokenizer, model)
    except Exception:
        _TURKISH_NER = False
    return _TURKISH_NER


class SummaryService:
    # --- Evrensel Regex kalıpları (2. aşama) ---
    _URL_RE = re.compile(r"https?://\S+")
    _TC_NO_RE = re.compile(r"\b[1-9]\d{10}\b")          # 11 haneli T.C. Kimlik No
    _PHONE_RE = re.compile(r"(\+?90\s?)?(\d{3})\s?(\d{3})\s?(\d{2})\s?(\d{2})")  # Telefon
    _IBAN_RE = re.compile(r"\bTR[0-9]{2}[A-Z0-9]{10,30}\b")  # IBAN
    _EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b")  # E-posta
    _DATE_RE = re.compile(r"\b\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\b")  # DD.MM.YYYY vb.
    _BARCODE_RE = re.compile(
        r"\b(yok|barkod|doğrulama|doğrulama kodu|numara)\b\s*:\s*([A-Za-z0-9ĞÜŞİÖÇğüşıöç ./-]{4,60})",
        re.IGNORECASE,
    )
    # 1. Ön maskeleme: YOK ile başlayan bağımsız barkod kodları (etiketsiz)
    _YOK_BARKOD_RE = re.compile(r"\bYOK[A-Z0-9]{10,20}\b", re.IGNORECASE)
    # 1. Ön maskeleme: etiketsiz 11 haneli T.C. Kimlik No
    _TC_11_RE = re.compile(r"\b[1-9][0-9]{10}\b")
    # 1. Ön maskeleme: GG.AA.YYYY / DD.MM.YYYY tarih kalıpları
    _DATE_SIMPLE_RE = re.compile(r"\b\d{1,2}[./]\d{1,2}[./]\d{2,4}\b")
    # 1. Ön maskeleme: UYRUK ... kalıpları
    _UYRUK_RE = re.compile(r"\bUYRUK\b[^\n]{0,80}", re.IGNORECASE)
    # 1b. Uzun sayı (12-16 hane): telefon regex'i'nden ÖNCE maskelenir
    _LONG_NUM_RE = re.compile(r"\b\d{12,16}\b")
    # 1c. Alt alta bölünmüş tek basamaklı rakam blokları (tablo kutucukları, 10+ satır)
    _DIGIT_BLOCK_RE = re.compile(r"(?:^[ \t]*\d[ \t]*$\s?){10,}", re.MULTILINE)
    # 1d. Adres anahtar kelimeleri (büyük kelime, token olarak)
    _ADDRESS_TOKEN_RE = re.compile(r"\b(?:MH|CD|SK|APT|BLV|SOK|SOKAK)\b", re.IGNORECASE)
    _ADDRESS_SUBSTR_RE = re.compile(r"(?:MAH|MAHALLES|APARTMAN|CAD|CADDES)", re.IGNORECASE)
    _ADDRESS_NO_RE = re.compile(r"\bNO\s*:", re.IGNORECASE)
    # Kimlik/belge etiketli satırlar adres olarak maskelenmez (T.C. Kimlik No: vb.)
    _IDENTITY_LABEL_RE = re.compile(
        r"\b(KİMLIK|TC|PASAPORT|BELGE|SİCİL|AD\s*SOYAD|TARİH|KAYIT|SICIL)\b",
        re.IGNORECASE,
    )
    # 1e. Tabloda tek başına kalan tamamı büyük harfli kelime (isim parçası)
    _STANDALONE_CAPS_RE = re.compile(r"^[A-ZĞÜŞİÖÇİÂÃÊÕØ]{3,15}$")
    # 1f. İki+ kelimeli, tamamı büyük harfli (boşluklu) satır: OCR kaynaklı isimler
    _MULTIWORD_CAPS_RE = re.compile(r"^[A-ZÇĞİÖŞÜÂÃÊÕØ\s]{5,}$")
    _COMMON_WORDS_RE = re.compile(
        r"\b(?:EVET|HAYIR|TANIMSIZ|YOK|VAR|BU|ŞU|O|BEN|SEN|SİZ|DEĞİL|ONAYSA"
        r"|AKTİF|PASİF|KAYITLI|KAYITSIZ|SIHIRLI|GIZLI|ACIK|CAPAK|GERÇEK"
        r"|TARİH|TÜR|DURUM|SINIF|PROGRAM|ODEME|ALT|UST|GENEL|OZET|AYRI"
        r"|ADI|SOYADI|NO|NO\s*:)\b",
        re.IGNORECASE,
    )

    # İsim etiketleri (koruma listesi)
    _PARENT_NAME_LABEL_RE = re.compile(
        r"(anneadı|babaadı|anne adi|baba adi|anne adı|baba adı)\s*[:]?",
        re.IGNORECASE,
    )
    _AD_SOYAD_LABEL_RE = re.compile(
        r"(adı\s*/\s*soyadı|soyadı\s*/\s*adı|adı|soyadı|\bad\b|\bsoyad\b)\s*[:]?",
        re.IGNORECASE,
    )

    # Tek başına ":" veya "**" gibi gürültü satırları
    _NOISE_LINE_RE = re.compile(r"^[: \-*._]{1,5}$")

    # Örgüt/kurum kelimeleri: NER ORG etiketine Dokunulmaz kalacak kelimeler
    _ORG_WORDS_RE = re.compile(
        r"\b(üniversite|bölüm|fakülte|meslek|yüksekokulu|devlet|kapısına|barkodlu|belge|doğrulama|türkiye|cumhuriyeti|ankara|giresun|yükseköğretim|başkanlığı|kamu|tc|no|iö|pr|ii|iii|iv|v|vi|kimlik|numara|kodu|kod|öğrenci|eğitim|tür|öğrenim|süre|ikinci|birinci|öğretim|ilgili|makama)\b",
        re.IGNORECASE,
    )

    # Özet için anlamlı cümle kalıpları
    # Özet için anlamlı cümle kalıpları
    _MEANINGFUL_SENTENCE_RE = re.compile(
        r"(kurum|üniversite|okul|şehir|il|program|bölüm|fakülte|sınıf|snf|durum|status|aktif|kayıt|belge|doğrulama|öğrenci|tarih|yıl|gün|ay|ücret|tutar|fiyat|miktar|deneyim|beceri|sertifika|eğitim|iş|çalışma|proje|görev|sorumluluk|yetkinlik|teknoloji|yazılım|donanım|mühendis|uzman|yönetici|analist|geliştirici|tasarım|üretim|satış|pazarlama|finans|muhasebe|hukuk|sağlık|tedavi|hasta|ilaç|tedavi|rapor|analiz|sonuç|öneri|karar|amaç|hedef|strateji|plan|bütçe|gelir|gider|kar|zarar|vergi|kdv|fatura|tutar|toplam|adet|miktar|birim|fiyat|ödeme|teslim|sözleşme|madde|taraflar|yükümlülük|hak|borç)",
        re.IGNORECASE | re.UNICODE,
    )

    def __init__(self):
        self.mask_pii = False
        self._inline_matchers = self._build_field_matchers(standalone=False)
        self._standalone_matchers = self._build_field_matchers(standalone=True)
        self._prefix_matchers = self._build_field_matchers(prefix=True)

    @staticmethod
    def _fold_pattern(pattern):
        """Deseni fold'lar; Regex kaçışlarını (\s, \d ...) büyük harfe çevirmemizi önler."""
        escapes = {}

        def _protect(match):
            token = f"\x00{len(escapes)}\x00"
            escapes[token] = match.group(0)
            return token

        protected = re.sub(r"\\.", _protect, pattern)
        folded = _fold(protected)
        for token, escape in escapes.items():
            folded = folded.replace(token, escape)
        return folded

    def _build_field_matchers(self, standalone=False, prefix=False):
        matchers = []
        for label, pattern in self._FIELD_SPECS:
            folded_pattern = "(?:" + self._fold_pattern(pattern) + ")"
            if prefix:
                suffix = r"(?=\s*(?:[:\-–]|/|$))"
            else:
                suffix = r"\s*[:\-–]?\s*$" if standalone else r"\s*[:\-–]\s*(.+?)\s*$"
            regex = re.compile(
                r"^\s*(?:[•*\-\s]*)" + folded_pattern + suffix,
                re.IGNORECASE,
            )
            matchers.append((label, regex))
        return matchers

    def _match_field_line(self, line, matchers):
        folded = _fold(line)
        for label, regex in matchers:
            match = regex.match(folded)
            if match:
                return label, match
        return None

    def _is_label_like(self, line):
        """Satır bir etiketle başlıyorsa (etiketi + ':' veya '/...' ile) değer değil etkettir."""
        folded = _fold(line)
        for _label, regex in self._prefix_matchers:
            if regex.match(folded):
                return True
        return False

    @staticmethod
    def mask_text(text, mask_pii=False, use_ner=True):
        if not text or not mask_pii:
            return text

        # =====================================================================
        # AŞAMA 1: TÜRKÇE NER (savasy/bert-base-turkish-ner-cased)
        # PER -> [AD SOYAD GIZLENDI]
        # LOC -> [ADRES GIZLENDI]
        # ORG -> dokunulmaz (resmi başlıklar ve kurum adları korunur)
        # =====================================================================
        if use_ner:
            ner = _get_turkish_ner()
            if ner:
                try:
                    import torch
                    tokenizer, model = ner
                    inputs = tokenizer(
                        text,
                        return_tensors="pt",
                        truncation=True,
                        max_length=512,
                        return_offsets_mapping=True,
                    )
                    # Model'e sadece geçerli kwarg'ları ver (offset_mapping tokenizer-only)
                    model_inputs = {
                        k: v for k, v in inputs.items() if k != "offset_mapping"
                    }
                    with torch.no_grad():
                        logits = model(**model_inputs).logits
                    word_ids = inputs.word_ids(batch_index=0)
                    offsets = inputs["offset_mapping"][0].tolist()
                    tag_ids = logits[0].argmax(dim=-1).tolist()
                    id2label = model.config.id2label
                    # Token gruplarını birleştir (simple aggregation benzeri)
                    entities = []
                    current = None
                    for word_id, (start, end), tag_id in zip(word_ids, offsets, tag_ids):
                        if word_id is None:
                            continue
                        label = id2label.get(tag_id, "O")
                        if label.startswith("B-") or current is None or current["entity_group"] != label[2:]:
                            if current is not None:
                                entities.append(current)
                            current = {
                                "entity_group": label[2:],
                                "start": start,
                                "end": end,
                                "word": text[start:end],
                            }
                        else:
                            current["end"] = end
                    if current is not None:
                        entities.append(current)
    
                    # En soldan sağa doğru işle, offset'leri ters sırayla uygula
                    masked_chars = list(text)
                    for ent in sorted(entities, key=lambda e: e["start"], reverse=True):
                        start = ent["start"]
                        end = ent["end"]
                        label = ent["entity_group"]
                        if re.fullmatch(r"[\d\s./-]+", ent["word"]):
                            # Sadece rakamdan oluşan NER çıktısı sayı kurallarından geçer; LOC/PER yapma
                            continue
                        if label == "PER":
                            replacement = "[AD SOYAD GIZLENDI]"
                        elif label == "LOC":
                            replacement = "[ADRES GIZLENDI]"
                        else:
                            # ORG, MISC vb. dokunulmaz
                            continue
                        masked_chars[start:end] = list(replacement)
                    text = "".join(masked_chars)
                except Exception:
                    # NER başarısız olsa bile regex aşamasına devam et
                    pass

        # =====================================================================
        # AŞAMA 2: EVRENSEL REGEX (sayısal ve formatlı PII)
        # =====================================================================
        # 0. Ön maskeleme: etiket olmasa bile PII'yi gizler
        text = SummaryService._YOK_BARKOD_RE.sub("[GIZLENDI]", text)
        # 1) Uzun sayı (12-16 hane): telefon regex'i'nden ÖNCE tamamını maskele
        text = SummaryService._LONG_NUM_RE.sub("[SICIL/DOSYA NO GIZLENDI]", text)
        # 2) Alt alta bölünmüş tek basamaklı rakam blokları (tablo kutucukları)
        text = SummaryService._DIGIT_BLOCK_RE.sub("[TCKN / NUMARA GIZLENDI]\n", text)
        text = SummaryService._TC_11_RE.sub("[GIZLENDI]", text)
        text = SummaryService._DATE_SIMPLE_RE.sub("[TARIH GIZLENDI]", text)
        text = SummaryService._UYRUK_RE.sub("[UYRUK GIZLENDI]", text)

        # 1. Gürültü satırlarını temizle
        lines = text.split("\n")
        lines = [l for l in lines if not SummaryService._NOISE_LINE_RE.match(l)]
        text = "\n".join(lines)

        # 2. URL'leri placeholder'a çevir
        url_store = {}

        def _url_repl(m):
            idx = len(url_store)
            token = f"__URL_{idx}__"
            url_store[token] = m.group(0)
            return token

        text = SummaryService._URL_RE.sub(_url_repl, text)

        # URL placeholder'larını korumak için null-byte ile sarmala
        url_guard = {}
        for token in list(url_store.keys()):
            guard = f"\x00{token}\x00"
            url_guard[guard] = token
            text = text.replace(token, guard)

        # 3. T.C. Kimlik No
        text = SummaryService._TC_NO_RE.sub("[TC GIZLENDI]", text)

        # 4. Telefon numarası
        text = SummaryService._PHONE_RE.sub("[TELEFON GIZLENDI]", text)

        # 5. IBAN
        text = SummaryService._IBAN_RE.sub("[IBAN GIZLENDI]", text)

        # 6. E-posta
        text = SummaryService._EMAIL_RE.sub("[E-POSTA GIZLENDI]", text)

        # 7. Doğum tarihi (genel)
        text = SummaryService._DATE_RE.sub("[TARIH GIZLENDI]", text)

        # 8. Etiket + değer isim maskeleme (Anne Adı, Baba Adı, Adı/Soyadı)
        text_lines = text.split("\n")
        masked_lines = []
        prev_was_name_value = False
        _NAME_TWO_WORD_ALL = re.compile(
            r"\b([A-ZĞÜŞİÖÇİÜ][a-zğüşiöç]{2,20})\s+([A-ZĞÜŞİÖÇİÜ][a-zğüşiöç]{2,30})\b"
            r"|\b[A-ZĞÜŞİÖÇİÜ]{2,20}\s+[A-ZĞÜŞİÖÇİÜ]{2,30}\b"
        )
        _NAME_SINGLE = re.compile(r"\b[A-ZĞÜŞİÖÇİÜ]{2,30}\b")
        # İki kelimeli isim tek kelimeden önce denenerek nested maskeyi önler
        _NAME_TWO_WORD_SINGLE = re.compile(
            r"\b([A-ZĞÜŞİÖÇİÜ][a-zğüşiöç]{2,20})\s+([A-ZĞÜŞİÖÇİÜ][a-zğüşiöç]{2,30})\b"
            r"|\b[A-ZĞÜŞİÖÇİÜ]{2,20}\s+[A-ZĞÜŞİÖÇİÜ]{2,30}\b"
            r"|\b[A-ZĞÜŞİÖÇİÜ]{2,30}\b"
        )
        _NAME_LABEL_RE = re.compile(
            r"(?:anneadı|babaadı|anne adi|baba adi|anne adı|baba adı|"
            r"adı\s*/\s*soyadı|soyadı\s*/\s*adı|adı|soyadı|\bad\b|\bsoyad\b)\s*[:]?",
            re.IGNORECASE,
        )
        _NAME_LINE_RE = re.compile(
            r"[A-ZĞÜŞİÖÇİÜ]{2,30}|[A-ZĞÜŞİÖÇİÜ][a-zğüşiöç]{2,30}"
            r"|[A-ZĞÜŞİÖÇİÜ]{2,20}\s+[A-ZĞÜŞİÖÇİÜ]{2,30}"
            r"|[A-ZĞÜŞİÖÇİÜ][a-zğüşiöç]{2,20}\s+[A-ZĞÜŞİÖÇİÜ][a-zğüşiöç]{2,30}",
            re.IGNORECASE,
        )

        def _mask_name_value(value):
            # İki kelimeli isim önce, tek kelime ikinci; tek re.sub ile nested maskeyi önle
            value = _NAME_TWO_WORD_SINGLE.sub("[AD SOYAD GIZLENDI]", value)
            return value

        def _mask_after_all_labels(line):
            """Her etiket sonrasındaki değeri maskele; örn. 'Adı / Soyadı X Anne Adı Y' -> 'Adı / Soyadı [MASK] Anne Adı [MASK]'."""
            matches = list(_NAME_LABEL_RE.finditer(line))
            if not matches:
                return line
            parts = [line[: matches[0].start()]]
            for idx, m in enumerate(matches):
                parts.append(m.group(0))
                val_end = matches[idx + 1].start() if idx + 1 < len(matches) else len(line)
                parts.append(_mask_name_value(line[m.end() : val_end]))
            return "".join(parts)

        pending_name_value = False
        for i, line in enumerate(text_lines):
            # Skip satırlar zaten maskeleme içerenleri (NER çıktısı gibi)
            if "[AD SOYAD GIZLENDI]" in line or "[GIZLENDI]" in line:
                masked_lines.append(line)
                prev_was_name_value = False
                pending_name_value = False
                continue

            # 'Adı' / ': UFUK' veya 'Soyadı' / ': CEYLAN' gibi sütunlu OCR satırları
            if pending_name_value:
                if _NAME_LABEL_RE.search(line):
                    pending_name_value = False
                elif _NAME_LINE_RE.fullmatch(line.strip()) or _STANDALONE_CAPS_RE.fullmatch(line.strip()):
                    masked_lines.append("[AD SOYAD GIZLENDI]")
                    pending_name_value = False
                    prev_was_name_value = True
                    continue
                else:
                    pending_name_value = False

            if prev_was_name_value and re.fullmatch(r":\s*", line):
                pending_name_value = True
                masked_lines.append("")
                prev_was_name_value = False
                continue
            if prev_was_name_value and re.fullmatch(r":\s*.+", line):
                masked_lines.append("[AD SOYAD GIZLENDI]")
                prev_was_name_value = False
                continue
            # 3) Adres anahtar kelimeli satırlar -> tüm satır maskelenir
            # (kimlik/belge etiketli satırlar hariç: T.C. Kimlik No, Belge No, Sicil No vb.)
            if (
                SummaryService._ADDRESS_NO_RE.search(line)
                or SummaryService._ADDRESS_TOKEN_RE.search(line)
                or SummaryService._ADDRESS_SUBSTR_RE.search(line)
            ) and not SummaryService._IDENTITY_LABEL_RE.search(line):
                masked_lines.append("[ACIK ADRES GIZLENDI]")
                prev_was_name_value = False
                continue
            if _NAME_LABEL_RE.search(line):
                line = _mask_after_all_labels(line)
                masked_lines.append(line)
                prev_was_name_value = True
                continue
            if i > 0 and (
                SummaryService._PARENT_NAME_LABEL_RE.search(text_lines[i - 1])
                or SummaryService._AD_SOYAD_LABEL_RE.search(text_lines[i - 1])
            ) and _NAME_LINE_RE.fullmatch(line.strip()):
                masked_lines.append("[AD SOYAD GIZLENDI]")
                prev_was_name_value = True
                continue
            if prev_was_name_value and _NAME_LINE_RE.fullmatch(line.strip()):
                masked_lines.append("[AD SOYAD GIZLENDI]")
                prev_was_name_value = True
                continue
            # 4) Tek başına büyük harfli tek kelime (tablo kutucuğundan kopmuş isim parçası)
            _cap_m = SummaryService._STANDALONE_CAPS_RE.fullmatch(line.strip())
            if _cap_m and not SummaryService._is_protected_word(_cap_m.group(0)):
                masked_lines.append("[AD SOYAD GIZLENDI]")
                prev_was_name_value = False
                continue
            # 4b) İki+ kelimeli tamamı büyük harfli satır (boşluklu OCR isimleri)
            _words = line.strip().split()
            if (
                len(_words) >= 2
                and SummaryService._MULTIWORD_CAPS_RE.fullmatch(line.strip())
                and all(not SummaryService._is_protected_word(w) for w in _words)
            ):
                masked_lines.append("[AD SOYAD GIZLENDI]")
                prev_was_name_value = False
                continue
            masked_lines.append(line)
            prev_was_name_value = False
        text = "\n".join(masked_lines)

        # 8a. NER parçalanmış isimlerde etiketler arası tek/iki büyük harf artığını birleştir
        text = re.sub(
            r"(\[AD SOYAD GIZLENDI\])\s*([A-Z]{1,2})\s*(?=\[AD SOYAD GIZLENDI\])",
            r"\1",
            text,
        )

        # 8b. Mask etiketinden sonra kalan tamamı büyük harfli isim/parçalarını gizle
        text = re.sub(
            r"(\[[^\]]*GIZLENDI[^\]]*\]\s*)([A-ZĞÜŞİÖÇİÜÂÃÊÕØ]{3,30})(?=\s|$)",
            r"\1[AD SOYAD GIZLENDI]",
            text,
        )

        # 9. İç içe geçmiş / yinelenen çift maskelemeyi normalize et
        _NAME_MASK = "[AD SOYAD GIZLENDI]"
        # Yinelenen komşu maskeleri tek bir maskeye indir
        text = re.sub(
            r"(?:" + re.escape(_NAME_MASK) + r"\s*){2,}",
            _NAME_MASK,
            text,
        )
        # İç içe kalan köşeli parantezleri düzelt
        text = text.replace("[[", "[").replace("]]", "]")
        # Kalan çift maskeleri (ör. [MASK] [MASK]) yeniden birleştir
        text = re.sub(
            r"\[AD SOYAD GIZLENDI\]\s*\[AD SOYAD GIZLENDI\]",
            _NAME_MASK,
            text,
        )

        # 10. Barkod / doğrulama kodu
        text = SummaryService._BARCODE_RE.sub(lambda m: f"{m.group(1)}: [KOD GIZLENDI]", text)

        # 11. Null-byte korumasını kaldır ve URL'leri geri yükle
        for guard, token in url_guard.items():
            text = text.replace(guard, token)
        for token, url in url_store.items():
            text = text.replace(token, url)

        # 12. Son güvenlik temizliği: iç içe/parantez ve yinelenen maskeleri düzelt
        text = text.replace("[[", "[").replace("]]", "]")
        text = re.sub(
            r"(?:" + re.escape(_NAME_MASK) + r"\s*){2,}",
            _NAME_MASK,
            text,
        )

        # Mask etiketleri arası boşluk: [AD SOYAD GIZLENDI][ACIK ADRES GIZLENDI] -> [AD SOYAD GIZLENDI] [ACIK ADRES GIZLENDI]
        text = re.sub(
            r"(\[[^\]]*GIZLENDI[^\]]*])\s*(\[[^\]]*GIZLENDI[^\]]*\])",
            r"\1 \2",
            text,
        )
        # Çift boşlukları tek boşluğa indir
        text = re.sub(r"[ \t]{2,}", " ", text)

        return text

    def _mask_text(self, text, use_ner=True, mask_pii=None):
        if mask_pii is None:
            mask_pii = self.mask_pii
        return self.mask_text(text, mask_pii, use_ner=use_ner)

    @staticmethod
    def _is_protected_word(word):
        """Tek başına büyük harfli kelimenin isim parçası değilse korur."""
        folded = _fold(word)
        if folded in _PROTECTED_CAPS:
            return True
        if SummaryService._COMMON_WORDS_RE.search(word):
            return True
        return False

    @staticmethod
    def _clean_sentence(s):
        s = re.sub(r"^[:\-*.\s]+", "", s)
        s = re.sub(r"[:\-*.\s]+$", "", s)
        s = re.sub(r"\s+", " ", s).strip()
        return s

    # Özet alanları: (görünen etiket, satır başlığında aranacak desen)
    _FIELD_SPECS = [
        ("Adı / Soyadı", r"adi\s*/\s*soyadi|adi\s+soyadi|ad\s*/\s*soyad|ad\s+soyad"),
        ("Anne Adı", r"anne\s+adi|anneadi"),
        ("Ana Adı", r"ana\s+adi|anaadi"),
        ("Baba Adı", r"baba\s+adi|babaadi"),
        ("T.C. Kimlik No", r"t\.?\s*c\.?\s*(?:kimlik|knd)\s*(?:no|numarasi)?|kimlik\s*(?:no|numarasi)"),
        ("Doğum Tarihi", r"dogum\s*tarihi"),
        ("İşe Başlama Tarihi", r"ise\s*baslama\s*tarihi|ise\s*giris\s*tarihi|baslama\s*tarihi"),
        ("Uyruk", r"uyruk"),
        ("Kayıt Tarihi", r"kayit\s*tarihi"),
        ("Öğrenim Türü / Süresi", r"egitim\s*turu|ogrenim\s*suresi"),
        ("Kurum / Üniversite", r"kurum(?:\s*adi)?|universite|okul"),
        ("Program / Bölüm", r"program(?:\s*muzik)?|bolum|fakulte"),
        ("Sınıf", r"sinif"),
        ("Durum", r"(?:ogrencilik\s*)?durum|status"),
        ("Belge No / Sicil", r"belge\s*no|belgeno|dosya\s*no|sicil(?:\s*no)?|sicil\s*numarasi"),
        ("Tutar", r"tutar|ucret|miktar|fiyat"),
        ("Mezuniyet Yılı", r"mezuniyet\s*yili|mezuniyeti"),
        ("Meslek", r"meslek"),
    ]

    # Belge türü kalıpları (özet başlığı için)
    _DOC_TYPE_PATTERNS = [
        (r"öğrenci belgesi", "Öğrenci Belgesi"),
        (r"öğrenim belgesi", "Öğrenim Belgesi"),
        (r"işe giriş", "İşe Giriş Belgesi"),
        (r"vergi levhası", "Vergi Levhası"),
        (r"sosyal güvenlik|\bssen\b|\bssk\b", "Sosyal Güvenlik Kurumu Belgesi"),
        (r"mezuniyet", "Mezuniyet Belgesi"),
        (r"denklik", "Denklik Belgesi"),
        # Genel belge türleri
        (r"özgeçmiş|cv|resume|curriculum vitae", "Özgeçmiş (CV)"),
        (r"eğitim.*iş deneyimi|iş deneyimi.*eğitim", "Özgeçmiş (CV)"),
        (r"beceriler.*sertifikalar|sertifikalar.*beceriler", "Özgeçmiş (CV)"),
        (r"fatura|kdv|toplam tutar|fatura no", "Fatura / Mali Belge"),
        (r"taraflar.*madde|madde.*taraflar", "Sözleşme"),
        (r"sözleşme", "Sözleşme"),
        (r"dilekçe", "Dilekçe"),
        (r"rapor", "Rapor"),
        (r"makale|abstract", "Makale / Akademik Metin"),
        (r"transkript", "Transkript"),
    ]

    _VALUE_NOISE_RE = re.compile(r"^[:\-–|*.\s]+$")

    # Kurum/universite adları özetlemede korunur (NER'de LOC olarak maskelenmesin)
    _INSTITUTION_PHRASE_RE = re.compile(
        r"(?:[A-ZÇĞİÖŞÜ][a-zçğıöşü]*[ \t]+){0,3}"
        r"(?:ÜNİVERSİTE(?:Sİ)?|UNIVERSITE(?:Sİ)?|OKUL|MESLEK|BÖLÜMÜ?|FAKÜLTE|KURULU?|BAŞKANLIK|YÜKSEKÖĞRETİM)",
        re.IGNORECASE,
    )

    @staticmethod
    def mask_fields(fields, mask_pii=True):
        """Alanları maskeler; Uyruk (milliyet) her zaman gizlenir."""
        if not mask_pii:
            return fields

        masked = {}
        for label, value in (fields or {}).items():
            if label == "Uyruk":
                masked[label] = "[UYRUK GIZLENDI]"
            elif label == "T.C. Kimlik No":
                masked[label] = "[GIZLENDI]"
            else:
                masked[label] = SummaryService.mask_text(value, mask_pii=True, use_ner=False)
        return masked

    def _extract_cv_bullets(self, text):
        """CV ve kısa satırlı belgelerde en önemli maddeleri çıkar."""
        bullets = []
        seen = set()
        lorem_re = re.compile(r"lorem\s+ipsum|dolor\s+sit\s+amet", re.IGNORECASE)

        # Başlık satırlarını tespit et
        heading_re = re.compile(
            r"^(BECERİLER|SERTİFİKALAR|DİLLER|EĞİTİM|DENEYİM|İŞ DENEYİMİ|"
            r"YETENEKLER|PROJELER|REFERANSLAR|ÖZET|PROFİL|HAKKIMDA|"
            r"EDUCATION|SKILLS|EXPERIENCE|CERTIFICATES|LANGUAGES)\s*$",
            re.IGNORECASE,
        )
        year_range_re = re.compile(r"\d{4}\s*[-–]\s*\d{4}")

        lines = [l.strip() for l in text.split("\n") if l.strip()]
        in_section = False
        for i, line in enumerate(lines):
            if lorem_re.search(line):
                continue
            if len(line) < 3 or len(line) > 120:
                continue
            if heading_re.match(line):
                in_section = True
                continue
            # Yıl aralığı içeren satırlar (iş deneyimi)
            if year_range_re.search(line):
                in_section = True
                if line not in seen:
                    seen.add(line)
                    bullets.append(line)
                continue
            # Kısa madde: harf içeriyor, rakam ağırlıklı değil
            if in_section and not self._is_label_like(line) and not re.fullmatch(r"[\W\d_]+", line):
                # Çok kısa veya çok uzun değil
                if 3 <= len(line.split()) <= 15:
                    if line not in seen:
                        seen.add(line)
                        bullets.append(line)

        # Eğer section-based extraction az sonuç verdiyse, genel kısa satırları al
        if len(bullets) < 3:
            for line in lines:
                if lorem_re.search(line):
                    continue
                if len(line) < 3 or len(line) > 120:
                    continue
                if self._is_label_like(line):
                    continue
                if re.fullmatch(r"[\W\d_]+", line):
                    continue
                words = line.split()
                if 2 <= len(words) <= 12:
                    if line not in seen:
                        seen.add(line)
                        bullets.append(line)
                        if len(bullets) >= 8:
                            break

        return bullets[:8]
        masked = {}
        for key, value in (fields or {}).items():
            if key == "Uyruk":
                masked[key] = "[UYRUK GIZLENDI]"
            else:
                masked[key] = SummaryService.mask_text(value, mask_pii=True, use_ner=False)
        return masked

    def _mask_summary(self, text, mask_pii=True):
        """Özeti satır satır maskeler; kurum/universite adları korunur."""
        protected_parts = []

        def _protect(match):
            token = f" __INST{len(protected_parts)}__ "
            protected_parts.append(match.group(0))
            return token

        protected = self._INSTITUTION_PHRASE_RE.sub(_protect, text)
        out_lines = []
        for line in protected.split("\n"):
            if re.match(r"^\s*[•\s]*Uyruk\s*:", line, re.IGNORECASE):
                out_lines.append(
                    re.sub(
                        r"^(\s*[•\s]*Uyruk\s*:\s*).*$",
                        r"\1[UYRUK GIZLENDI]",
                        line,
                        flags=re.IGNORECASE,
                    )
                )
                continue
            if SummaryService._AD_SOYAD_LABEL_RE.search(line) or re.search(
                r"\b(?:anne|baba)\s+(?:adı|adi)\b", line, re.IGNORECASE
            ):
                out_lines.append(self._mask_text(line, use_ner=False, mask_pii=mask_pii))
            else:
                out_lines.append(self._mask_text(line, use_ner=not _CLOUD_MODE, mask_pii=mask_pii))
        masked = "\n".join(out_lines)
        for token, value in enumerate(protected_parts):
            masked = masked.replace(f" __INST{token}__ ", value)
        return masked

    def summarize(self, text, ratio=0.3, mask_pii=False):
        self.mask_pii = mask_pii
        if not text or not text.strip():
            masked_fallback = self._mask_text("Metin çıkarılamadı — OCR motoru kontrol edilmeli.")
            return masked_fallback, {}

        # Yerel alan çıkarımı ve özetleme (%100 yerel, API gerekmez)
        fields = self._postprocess_fields(self._extract_fields(text))
        summary = self._build_summary(text, fields)

        masked_summary = self._mask_summary(summary, mask_pii=mask_pii)
        masked_fields = self.mask_fields(fields, mask_pii=mask_pii)

        return masked_summary, masked_fields

    def _build_summary(self, text, fields):
        """Yapılandırılmış, başlık ve madde işaretli Türkçe özet."""
        lines = []

        doc_type = self._detect_document_type(text)
        if doc_type:
            lines.append(f"Belge Türü: {doc_type}")

        # Kurum / Üniversite
        kurum = fields.get("Kurum / Üniversite") or fields.get("Kurum")
        if kurum:
            lines.append(f"Kurum: {kurum}")

        # Tarihler
        tarih_lines = []
        if fields.get("Doğum Tarihi"):
            tarih_lines.append(f"Doğum Tarihi: {fields['Doğum Tarihi']}")
        if fields.get("İşe Başlama Tarihi"):
            tarih_lines.append(f"İşe Başlama Tarihi: {fields['İşe Başlama Tarihi']}")
        if fields.get("Kayıt Tarihi"):
            tarih_lines.append(f"Kayıt Tarihi: {fields['Kayıt Tarihi']}")
        if tarih_lines:
            lines.append("Tarihler:")
            lines.extend(f"• {t}" for t in tarih_lines)

        # Bölüm / Meslek
        bolum = (
            fields.get("Program / Bölüm")
            or fields.get("Meslek")
            or fields.get("Meslek / Bölüm")
        )
        if bolum:
            lines.append(f"Bölüm / Meslek: {bolum}")

        # Durum
        durum = fields.get("Durum") or fields.get("Öğrencilik Durumu")
        if durum:
            lines.append(f"Durum: {durum}")

        # Amaç cümleleri
        purpose = self._extract_purpose(text, limit=5)
        if purpose:
            lines.append("Amaç:")
            lines.extend(f"• {sentence}" for sentence in purpose)

        # CV / kısa satırlı belge için madde çıkarımı
        if not purpose or doc_type == "Özgeçmiş (CV)":
            bullets = self._extract_cv_bullets(text)
            if bullets:
                lines.append("Önemli Maddeler:")
                lines.extend(f"• {b}" for b in bullets[:8])
                # Çıkarılan Alanlar'a da ekle
                for i, b in enumerate(bullets[:8], 1):
                    fields[f"Madde {i}"] = b

        # Anahtar Bilgiler (zaten yukarıda listelenmeyen kalan alanlar)
        listed = {
            "Kurum / Üniversite", "Kurum", "Doğum Tarihi", "Kayıt Tarihi",
            "Program / Bölüm", "Meslek", "Meslek / Bölüm", "Durum",
            "Öğrencilik Durumu", "Sınıf", "Adı / Soyadı",
        }
        other = []
        for label, value in fields.items():
            if label not in listed:
                other.append(f"• {label}: {value}")
        if other:
            lines.append("Anahtar Bilgiler:")
            lines.extend(other)

        if not lines:
            # Genel belge için akıllı özetleme
            lines.append(f"Belge Türü: {self._detect_document_type(text)}")
            # Başlıkları ve önemli cümleleri topla
            headings = self._extract_headings(text)
            if headings:
                lines.append("Bölümler:")
                lines.extend(f"• {h}" for h in headings[:6])
            purpose = self._extract_purpose(text, limit=5)
            if purpose:
                lines.append("Önemli Bilgiler:")
                lines.extend(f"• {sentence}" for sentence in purpose)
            # Anahtar bilgiler
            fields = self._extract_basic_fields(text)
            if fields:
                lines.append("Anahtar Bilgiler:")
                lines.extend(f"• {k}: {v}" for k, v in fields.items())
            if len(lines) <= 1:
                lines.append("• Metin içeriği analiz edildi; detaylar temizlenmiş metinde.")

        return "\n".join(lines)

    def _detect_document_type(self, text):
        head = text[:3000].lower()
        # CV tespiti: birden fazla anahtar kelime
        cv_keywords = ["eğitim", "iş deneyimi", "beceriler", "sertifikalar", "deneyim", "yetenekler"]
        cv_count = sum(1 for kw in cv_keywords if kw in head)
        if cv_count >= 2:
            return "Özgeçmiş (CV)"
        # Fatura tespiti
        if any(kw in head for kw in ["fatura", "kdv", "toplam tutar", "fatura no", "vergi no"]):
            return "Fatura / Mali Belge"
        # Sözleşme tespiti
        if any(kw in head for kw in ["taraflar", "madde", "sözleşme", "sözlesme"]):
            return "Sözleşme"
        # Dilekçe tespiti
        if "dilekçe" in head or "dilekce" in head:
            return "Dilekçe"
        # Rapor tespiti
        if "rapor" in head:
            return "Rapor"
        # Makale tespiti
        if "makale" in head or "abstract" in head:
            return "Makale / Akademik Metin"
        # Transkript tespiti
        if "transkript" in head:
            return "Transkript"
        for pattern, label in self._DOC_TYPE_PATTERNS:
            if re.search(pattern, head, re.IGNORECASE):
                return label
        return "Genel Belge"

    def _extract_purpose(self, text, limit=2):
        """Yazılı metin (etiket değildir) satırlarını birleştirip amaç cümlelerini seç."""
        picked = []
        seen = set()
        buffer = []

        def flush():
            if not buffer:
                return
            paragraph = " ".join(buffer)
            buffer.clear()
            for raw in re.split(r"(?<=[.!?])\s+", paragraph):
                sentence = self._clean_sentence(raw)
                if 40 <= len(sentence) <= 400 and SummaryService._MEANINGFUL_SENTENCE_RE.search(sentence):
                    if sentence not in seen:
                        seen.add(sentence)
                        picked.append(sentence)

        for raw in text.split("\n"):
            line = raw.strip()
            if not line:
                continue
            is_prose = (
                not self._is_label_like(line)
                and len(line.split()) >= 8
                and not re.fullmatch(r"[\W\d_]+", line)
            )
            if is_prose:
                if buffer and not re.search(r"[.!?…:]$", buffer[-1]):
                    buffer.append(line)
                else:
                    flush()
                    buffer.append(line)
            else:
                flush()
        flush()
        return picked[:limit]

    def _extract_headings(self, text):
        """BÜYÜK HARFLİ satırları ve başlıkları çıkar."""
        headings = []
        seen = set()
        for raw in text.split("\n"):
            line = raw.strip()
            if not line or len(line) < 3 or len(line) > 80:
                continue
            if line.isupper() and not re.fullmatch(r"[\W\d_]+", line):
                if line not in seen:
                    seen.add(line)
                    headings.append(line.title())
        return headings

    def _extract_basic_fields(self, text):
        """Maske etiketlerini ve kurum/unvan ifadelerini çıkar."""
        fields = {}
        # Maske etiketlerini topla
        masks = re.findall(r"\[[A-ZÇĞİÖŞÜ\s/]+\s+GIZLENDI\]", text)
        mask_counts = {}
        for m in masks:
            mask_counts[m] = mask_counts.get(m, 0) + 1
        for mask, count in mask_counts.items():
            label = mask.strip("[]").replace("GIZLENDI", "").strip()
            if label:
                fields[label] = mask if count == 1 else f"{mask} (x{count})"

        # Kurum/şirket/unvan ifadelerini topla
        for pattern, label in [
            (r"(?:üniversite|üniversitesi|üniversitesi)", "Kurum"),
            (r"(?:şirket|şirketi|ltd\.?\s*şti\.?|a\.?\s*ş\.?)", "Kurum/Şirket"),
            (r"(?:mühendis|mühendisi|yazılım mühendisi)", "Meslek/Unvan"),
            (r"(?:doktor|doktoru|hemsire|hemsiresi)", "Meslek/Unvan"),
            (r"(?:öğretmen|öğretmeni|akademisyen)", "Meslek/Unvan"),
        ]:
            match = re.search(pattern, text, re.IGNORECASE)
            if match and label not in fields:
                # Etrafındaki kelimeyi al
                start = max(0, match.start() - 30)
                end = min(len(text), match.end() + 30)
                context = text[start:end].strip()
                fields[label] = context

        return fields

    def _extract_fields(self, text):
        """'Etiket : Değer' satırlarını ve tek satırlık etiketler + sonraki satır değerini çıkarır."""
        lines = [line.strip() for line in text.split("\n")]
        if not lines:
            return {}

        fields = {}
        consumed = set()

        for index, line in enumerate(lines):
            if index in consumed:
                continue

            hit = self._match_field_line(line, self._inline_matchers)
            if hit:
                label, match = hit
                value = self._clean_value(line[match.start(1):match.end(1)])
                if value:
                    fields[label] = value
                    consumed.add(index)
                continue

            label_match = self._match_field_line(line, self._standalone_matchers)
            if not label_match:
                # 'Doğum Tarihi / Uyruğu' gibi etiket + devam satırlarını da etiket say
                label_match = self._match_field_line(line, self._prefix_matchers)
            if not label_match:
                continue
            label = label_match[0]

            # T.C. numarası bazen etiketten önce gelir (tablo satırı)
            if label == "T.C. Kimlik No":
                prev = index - 1
                while prev >= 0 and (prev in consumed or not lines[prev]):
                    prev -= 1
                if prev >= 0 and re.fullmatch(r"[1-9]\d{10}", lines[prev]):
                    fields[label] = lines[prev]
                    consumed.add(prev)
                    consumed.add(index)
                    continue

            # OCR sırası: değer etiketten önce gelmiş olabilir (sonraki satır bir etiketse)
            next_index = index + 1
            while next_index < len(lines) and not lines[next_index]:
                next_index += 1
            if next_index < len(lines) and self._is_label_like(lines[next_index]):
                prev = index - 1
                while prev >= 0 and not lines[prev]:
                    prev -= 1
                if (
                    prev >= 0
                    and prev not in consumed
                    and not self._is_label_like(lines[prev])
                ):
                    fields[label] = self._clean_value(lines[prev])
                    consumed.add(prev)
                    consumed.add(index)
                    continue

            for future in range(index + 1, min(index + 8, len(lines))):
                if future in consumed:
                    continue
                if not lines[future]:
                    continue
                if self._is_label_like(lines[future]):
                    continue
                value = self._clean_value(lines[future])
                if value:
                    fields[label] = value
                    consumed.add(future)
                break
            consumed.add(index)

        return fields

    def _postprocess_fields(self, fields):
        """Doğum Tarihi / Uyruğu ve Program değerlerini ayrıştırır, Kurum'u doldurur, saçmalarını atar."""
        header_value_re = re.compile(
            r"^(?:ILK\s+SOYAD(I?)|SOYAD|AD\b|MESLEK(?:\s+AD[I]?\s+VE\s+KODU)?|"
            r"DOSYA\s+NO|SICIL\s+NUMARASI|IL|IL\s+KOD|ILCE|"
            r"MAHALLE\s*/\s*K[O]|BULVAR|CADDE-SOKAK)$",
            re.IGNORECASE,
        )
        single_letter_re = re.compile(r"^[A-ZÇĞİÖŞÜ]$")
        stray_letter_re = re.compile(r"^\[AD SOYAD GIZLENDI\][A-ZÇĞİÖŞÜ0-9]$")
        header_labels = {"Meslek", "Belge No / Sicil", "Baba Adı", "Ana Adı", "Kurum", "Uyruk"}
        cleaned = {}
        for label, value in fields.items():
            if not value:
                continue
            if header_value_re.fullmatch(_fold(value)):
                continue
            if (
                len(value) == 1
                and single_letter_re.fullmatch(value)
                and label in header_labels
            ):
                continue
            if stray_letter_re.fullmatch(value) and label in header_labels:
                continue
            if label == "Mezuniyet Yılı" and not re.search(r"\b(19|20)\d{2}\b", value):
                continue
            # T.C. Kimlik No: yalnızca 11 haneli sayı veya [GIZLENDI]
            if label == "T.C. Kimlik No" and not re.fullmatch(r"[1-9]\d{10}", value) and value != "[GIZLENDI]":
                continue
            # Öğrenim Türü: yalnızca ÖĞRETİM içeren satırlar
            if label == "Öğrenim Türü / Süresi" and "ÖĞRETİM" not in value.upper() and "OGRETIM" not in value.upper():
                continue
            # Baba Adı: tarih/uyruk satırı kaymasını engelle
            if label == "Baba Adı" and (re.search(r"\d{2}\.\d{2}\.\d{4}", value) or "[TARIH GIZLENDI]" in value):
                continue
            if label != "T.C. Kimlik No" and self._is_label_like(value):
                continue
            cleaned[label] = value

        fields = cleaned

        # --- SGK: Meslek / Bölüm - yalnızca gerçek meslek kalıbını ata ---
        meslek = fields.get("Program / Bölüm") or fields.get("Meslek") or fields.get("Meslek / Bölüm")
        if meslek:
            m = re.match(r"^\d{4}\.\d{2}-.+$", meslek.strip())
            if m:
                fields["Program / Bölüm"] = meslek.strip()
            elif meslek.strip().upper() in ("ESKİ", "ESKI", "YENİ") or "[AD SOYAD GIZLENDI]" in meslek:
                fields.pop("Program / Bölüm", None)
                fields.pop("Meslek", None)
                fields.pop("Meslek / Bölüm", None)
            # Diğer durumlarda (öğrenci belgesi vb.) mevcut değeri koru

        # --- DOĞUM TARİHİ / UYRUK ayrıştırma (eski mantık) ---
        doğum = fields.get("Doğum Tarihi")
        if doğum and " / " in doğum:
            parts = [part.strip() for part in doğum.split(" / ") if part.strip()]
            if len(parts) >= 2 and re.search(r"\d{1,2}[./]\d{1,2}[./]\d{2,4}", parts[0]):
                fields["Doğum Tarihi"] = parts[0]
                fields.setdefault("Uyruk", parts[1])

        # --- Tarih doğrulaması: sadece gerçek tarih formatı veya [TARIH GIZLENDI] ---
        date_re = re.compile(r"^\d{2}\.\d{2}\.\d{4}$")
        for label in ("Doğum Tarihi", "İşe Başlama Tarihi", "Kayıt Tarihi"):
            val = fields.get(label)
            if val and not date_re.match(val) and val != "[TARIH GIZLENDI]":
                fields.pop(label, None)

        # --- Boş/Hatalı Etiket Filtresi: değer başka bir form başlığıysa çıkar ---
        form_basliklari = {
            "doğum yeri", "soyadı", "adı", "anne adı", "baba adı", "tc", "kimlik no",
            "belge no", "doğum tarihi", "kayıt tarihi", "işe başlama tarihi", "uyruk",
            "cinsiyet", "kan grubu", "baba", "anne", "adres", "meslek", "bölüm", "program",
            "sınıf", "durum", "tutar", "mezuniyet yılı", "t.c. kimlik no", "sicil no",
            "dosya no", "belge no / sicil", "meslek kodu", "iö", "yeni", "eski",
        }
        for label in list(fields.keys()):
            val = fields[label]
            if not val:
                continue
            folded_val = _fold(val).strip()
            # Tam eşleşme veya form başlığı içerme kontrolü
            if folded_val in form_basliklari:
                fields.pop(label, None)
                continue
            # Ana Adı / Baba Adı gibi isim alanları form başlığı içeriyorsa çıkar
            if label in ("Ana Adı", "Baba Adı", "Anne Adı") and any(
                fb in folded_val for fb in ("DOGU M YERI", "DOGUM YERI", "SOYADI", "ADI", "TC", "KIMLIK", "BELGE", "MESLEK", "BOLUM", "PROGRAM")
            ):
                fields.pop(label, None)
                continue

        program = fields.get("Program / Bölüm")
        if program and "Kurum / Üniversite" not in fields and "/" in program:
            ilk = program.split("/", 1)[0].strip()
            if len(ilk) >= 4 and re.search(
                r"ÜNİVERSİTE|UNIVERSITE|OKUL|KURU", ilk, re.IGNORECASE
            ):
                fields["Kurum / Üniversite"] = ilk

        return fields

    def _clean_value(self, value):
        if value is None:
            return ""
        value = re.sub(r"\s+", " ", str(value)).strip(" :\t-.|*")
        if not value or self._VALUE_NOISE_RE.match(value):
            return ""
        if len(value) > 120:
            value = value[:120].rstrip()
        return value

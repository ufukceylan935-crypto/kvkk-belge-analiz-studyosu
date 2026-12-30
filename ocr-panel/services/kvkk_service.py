import os
import re

CLOUD_MODE = os.environ.get("CLOUD_MODE") == "1"


class KVKKService:
    """Hafif KVKK maskeleme servisi.

    CLOUD_MODE=1 iken torch/transformers (BERT NER) import edilmez;
    yalnızca hibrit Türkçe Regex/kural tabanlı maskeleme çalışır.
    Yerel ortamda (CLOUD_MODE yok) tam kapasite BERT NER + Regex çalışır.
    """

    def __init__(self):
        from services.summary_service import SummaryService
        self._svc = SummaryService()

    def mask_text(self, text, mask_pii=False, use_ner=True):
        if CLOUD_MODE:
            use_ner = False
        return self._svc.mask_text(text, mask_pii=mask_pii, use_ner=use_ner)

    def _mask_summary(self, text, mask_pii=True):
        return self._svc._mask_summary(text, mask_pii=mask_pii)

    def mask_fields(self, fields, mask_pii=True):
        return self._svc.mask_fields(fields, mask_pii=mask_pii)

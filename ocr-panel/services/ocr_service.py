import logging
import os
import cv2
import numpy as np
import fitz  # PyMuPDF
from PIL import Image

logger = logging.getLogger(__name__)

try:
    from rapidocr_onnxruntime import RapidOCR
    _RAPID_AVAILABLE = True
except Exception as exc:
    _RAPID_AVAILABLE = False
    logger.warning("RapidOCR yüklenemedi: %s", exc)

try:
    import pytesseract
    _TESSERACT_AVAILABLE = True
except Exception as exc:
    _TESSERACT_AVAILABLE = False
    logger.warning("Tesseract/pytesseract yüklenemedi: %s", exc)


def _pil_to_cv2(pil_image):
    return cv2.cvtColor(np.array(pil_image), cv2.COLOR_RGB2BGR)


def _cv2_to_pil(cv2_image):
    return Image.fromarray(cv2.cvtColor(cv2_image, cv2.COLOR_BGR2RGB))


def _deskew(image_cv2):
    """Hafif deskew: metin satırlarının eğimini düzeltir."""
    try:
        gray = cv2.cvtColor(image_cv2, cv2.COLOR_BGR2GRAY)
        gray = cv2.bitwise_not(gray)
        thresh = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)[1]
        coords = np.column_stack(np.where(thresh > 0))
        if coords.size == 0:
            return image_cv2
        angle = cv2.minAreaRect(coords)[-1]
        if angle < -45:
            angle = -(90 + angle)
        else:
            angle = -angle
        if abs(angle) < 0.5:
            return image_cv2
        (h, w) = image_cv2.shape[:2]
        center = (w // 2, h // 2)
        M = cv2.getRotationMatrix2D(center, angle, 1.0)
        rotated = cv2.warpAffine(image_cv2, M, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
        return rotated
    except Exception as exc:
        logger.warning("Deskew atlandı: %s", exc)
        return image_cv2


def _preprocess_for_ocr(pil_image):
    """Orijinali bozmadan ayrı kopyaya: gri tonlama, deskew, CLAHE."""
    orig = pil_image.convert("RGB")
    cv2_img = _pil_to_cv2(orig)
    proc = _deskew(cv2_img)
    gray = cv2.cvtColor(proc, cv2.COLOR_BGR2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(gray)
    proc_rgb = cv2.cvtColor(enhanced, cv2.COLOR_GRAY2RGB)
    return orig, _cv2_to_pil(proc_rgb)


class OCRService:
    def __init__(self):
        self._rapid = None
        if _RAPID_AVAILABLE:
            try:
                self._rapid = RapidOCR()
            except Exception as exc:
                self._rapid = None
                logger.warning("RapidOCR örneği oluşturulamadı: %s", exc)

    def _pdf_native_text(self, pdf_path):
        try:
            doc = fitz.open(pdf_path)
            parts = []
            try:
                for page in doc:
                    parts.append(page.get_text("text") or "")
            finally:
                doc.close()
            return "\n".join(parts).strip()
        except Exception as exc:
            logger.exception("PyMuPDF native text çıkarma hatası: %s", pdf_path)
            return ""

    def _pdf_to_images(self, pdf_path):
        images = []
        doc = fitz.open(pdf_path)
        try:
            for page in doc:
                pix = page.get_pixmap(dpi=200)
                img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                images.append(img)
        finally:
            doc.close()
        return images

    def _rapid_ocr(self, pil_image):
        if self._rapid is None:
            return "", "RapidOCR kullanılamıyor"
        try:
            result, _ = self._rapid(np.array(pil_image.convert("RGB")))
            lines = []
            for item in result or []:
                if item is None:
                    continue
                box, text, score = item
                if text:
                    lines.append(text)
            return "\n".join(lines), None
        except Exception as exc:
            logger.exception("RapidOCR hatası")
            return "", f"RapidOCR: {str(exc)}"

    def _tesseract_ocr(self, pil_image):
        if not _TESSERACT_AVAILABLE:
            return "", "Tesseract kurulu değil"
        try:
            text = pytesseract.image_to_string(pil_image, lang="tur+eng")
            return text.strip(), None
        except Exception as exc:
            logger.exception("Tesseract hatası")
            return "", f"Tesseract: {str(exc)}"

    def _ocr_image(self, pil_image):
        """Görüntüye OCR uygula; ön işleme uygulanmış kopyayı da dene."""
        result = {"text": "", "error": None, "status": "ok"}
        errors = []

        # Önce orijinal
        text, err = self._rapid_ocr(pil_image)
        if err:
            errors.append(err)
        if text.strip():
            result["text"] = text
            return result

        # RapidOCR ön işlemli kopya
        try:
            _, proc_img = _preprocess_for_ocr(pil_image)
            text, err = self._rapid_ocr(proc_img)
            if err:
                errors.append(err)
            if text.strip():
                result["text"] = text
                return result
        except Exception as exc:
            logger.exception("Ön işlemli RapidOCR hatası")
            errors.append(f"Ön işlemli RapidOCR: {str(exc)}")

        # Tesseract orijinal
        if _TESSERACT_AVAILABLE:
            text, err = self._tesseract_ocr(pil_image)
            if err:
                errors.append(err)
            if text.strip():
                result["text"] = text
                return result

            # Tesseract ön işlemli kopya
            try:
                _, proc_img = _preprocess_for_ocr(pil_image)
                text, err = self._tesseract_ocr(proc_img)
                if err:
                    errors.append(err)
                if text.strip():
                    result["text"] = text
                    return result
            except Exception as exc:
                logger.exception("Ön işlemli Tesseract hatası")
                errors.append(f"Ön işlemli Tesseract: {str(exc)}")
        else:
            errors.append("Tesseract kurulu değil")

        if errors:
            result["error"] = "; ".join(errors)
            result["status"] = "error"

        return result

    def extract_text(self, file_path, ext):
        ext = ext.lower()
        result = {"text": "", "error": None, "status": "ok"}

        try:
            if ext == "pdf":
                native = self._pdf_native_text(file_path)
                if native and len(native) > 10:
                    result["text"] = native
                    result["status"] = "ok"
                    return result
                elif native:
                    result["text"] = native
                    result["status"] = "ok"
                    result["error"] = "PDF native metin çok kısa; OCR önerilir."

                try:
                    images = self._pdf_to_images(file_path)
                except Exception as exc:
                    logger.exception("PyMuPDF PDF→görüntü hatası: %s", file_path)
                    result["error"] = f"PDF işleme hatası (PyMuPDF): {str(exc)}"
                    result["status"] = "error"
                    return result

                parts = []
                for img in images:
                    part = self._ocr_image(img)
                    parts.append(part.get("text", ""))
                    if part.get("error"):
                        result["error"] = (result["error"] or "") + "\n" + part["error"]

                result["text"] = "\n\n".join(parts).strip()
                if not result["text"] and result["error"]:
                    result["status"] = "error"
                return result

            try:
                image = Image.open(file_path).convert("RGB")
            except Exception as exc:
                logger.exception("Görüntü açılamadı: %s", file_path)
                result["error"] = f"Görüntü açılamadı: {str(exc)}"
                result["status"] = "error"
                return result

            part = self._ocr_image(image)
            result["text"] = part.get("text", "")
            result["error"] = part.get("error")
            result["status"] = part.get("status", "ok")
            return result

        except Exception as exc:
            logger.exception("OCR çıkarma hatası: %s", file_path)
            result["error"] = f"OCR çıkarma hatası: {str(exc)}"
            result["status"] = "error"
            return result

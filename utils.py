import io
import json
import os
import logging
from functools import lru_cache
import PyPDF2
from typing import Dict, Optional

class PDFTextError(ValueError):
    """A PDF could not be converted into readable text."""


@lru_cache(maxsize=1)
def _ocr_engine():
    from rapidocr_onnxruntime import RapidOCR
    return RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)


def _ocr_page(pdf_bytes: bytes, page_index: int) -> str:
    import pypdfium2 as pdfium
    document = pdfium.PdfDocument(pdf_bytes)
    try:
        page = document[page_index]
        try:
            bitmap = page.render(scale=2.5)
            try:
                result, _ = _ocr_engine()(bitmap.to_pil())
                return "\n".join(line[1] for line in (result or []))
            finally:
                bitmap.close()
        finally:
            page.close()
    finally:
        document.close()


@lru_cache(maxsize=2)
def extract_text_from_pdf(pdf_bytes: bytes) -> str:
    """Extract selectable text, using local OCR for scanned pages."""
    try:
        pdf_reader = PyPDF2.PdfReader(io.BytesIO(pdf_bytes))
        pages = []
        for i, page in enumerate(pdf_reader.pages):
            page_text = (page.extract_text() or "").strip()
            if len(page_text) < 40:
                logging.info("Running OCR on PDF page %s", i + 1)
                ocr_text = _ocr_page(pdf_bytes, i)
                if len(ocr_text.strip()) > len(page_text):
                    page_text = ocr_text.strip()
            logging.info("PDF page %s: %s extracted characters", i + 1, len(page_text))
            if page_text:
                pages.append(f"[Page {i + 1}]\n{page_text}")
        text = "\n\n".join(pages)
        if not text.strip():
            raise PDFTextError("No readable text was found, even after OCR. Please upload a clearer scan or a searchable PDF.")
        return text
    except PDFTextError:
        raise
    except Exception as e:
        logging.exception("PDF extraction failed")
        raise PDFTextError("Could not read this PDF. Check that it is not password-protected and that the OCR dependencies are installed.") from e

def clean_text(text: str) -> str:
    """Clean and normalize text."""
    # Remove extra whitespace
    text = " ".join(text.split())
    # Remove special characters that might affect speech
    text = text.replace("•", "")
    text = text.replace("…", "...")
    return text

def save_podcast_metadata(task_id: str, metadata: Dict) -> None:
    """Save podcast metadata to a JSON file."""
    try:
        os.makedirs("metadata", exist_ok=True)
        metadata_path = os.path.join("metadata", f"{task_id}.json")
        with open(metadata_path, "w", encoding="utf-8") as f:
            json.dump(metadata, f)
    except Exception as e:
        raise Exception(f"Error saving metadata: {str(e)}")

def get_podcast_metadata(task_id: str) -> Optional[Dict]:
    """Get podcast metadata from JSON file."""
    try:
        metadata_path = os.path.join("metadata", f"{task_id}.json")
        if not os.path.exists(metadata_path):
            return None
        with open(metadata_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        raise Exception(f"Error reading metadata: {str(e)}")

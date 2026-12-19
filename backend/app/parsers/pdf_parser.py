"""Extract bounded text from digital PDFs. No OCR or remote file upload."""

from io import BytesIO

from pypdf import PdfReader

MAX_PDF_BYTES = 2 * 1024 * 1024
MAX_PDF_PAGES = 10
MAX_PDF_CHARS = 24_000


class PDFValidationError(ValueError):
    pass


def parse_pdf_text(content: bytes) -> tuple[str, ...]:
    if not content.startswith(b"%PDF-"):
        raise PDFValidationError("Invalid PDF signature")
    if len(content) > MAX_PDF_BYTES:
        raise PDFValidationError("PDF exceeds the 2 MiB limit")
    try:
        reader = PdfReader(BytesIO(content), strict=True)
        if reader.is_encrypted:
            raise PDFValidationError("Encrypted PDFs are not supported")
        if not 1 <= len(reader.pages) <= MAX_PDF_PAGES:
            raise PDFValidationError("PDF must contain between 1 and 10 pages")
        pages = []
        size = 0
        for page in reader.pages:
            text = (page.extract_text() or "").strip()
            if not text:
                raise PDFValidationError("Every PDF page must contain extractable text")
            size += len(text)
            if size > MAX_PDF_CHARS:
                raise PDFValidationError("PDF extracted text exceeds 24,000 characters")
            pages.append(text)
        return tuple(pages)
    except PDFValidationError:
        raise
    except Exception as exc:
        raise PDFValidationError("Unable to parse PDF text") from exc

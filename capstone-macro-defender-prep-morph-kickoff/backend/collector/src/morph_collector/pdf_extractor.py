from __future__ import annotations

import io
import logging
import re
from pathlib import Path

import pdfplumber

from morph_collector.hash_util import normalize_text

# Suppress noisy pdfminer MediaBox/CropBox warnings on government PDFs
logging.getLogger("pdfminer").setLevel(logging.ERROR)

_STARTXREF_RE = re.compile(rb"startxref\s+(\d+)\s+%%EOF")


class PdfTextExtractionError(RuntimeError):
    """Raised when a downloaded PDF cannot yield readable text."""


class PdfIntegrityError(ValueError):
    """Raised when a PDF payload is truncated, incomplete, or structurally corrupted."""


def validate_pdf_bytes(blob: bytes) -> None:
    """Verify PDF header, trailer/EOF markers, and structural readability via pdfplumber.

    Allows valid image-only (scanned) PDFs with zero extractable text so they can be
    preserved for OCR/Extraction AI, while rejecting truncated or corrupted PDFs before
    saving to disk or confirming a notice version.
    """
    if not blob.startswith(b"%PDF-"):
        raise PdfIntegrityError("Downloaded file is not a valid PDF header (%PDF-)")

    tail = blob[-1024:]
    if b"%%EOF" not in tail:
        raise PdfIntegrityError("Incomplete or truncated PDF: missing %%EOF marker near end of file")

    matches = list(_STARTXREF_RE.finditer(tail))
    if not matches:
        raise PdfIntegrityError("Incomplete or truncated PDF: missing valid startxref/%%EOF trailer")

    xref_offset = int(matches[-1].group(1))
    if xref_offset <= 0 or xref_offset >= len(blob):
        raise PdfIntegrityError(
            f"Incomplete or corrupted PDF: startxref offset ({xref_offset}) is outside payload size ({len(blob)})"
        )

    try:
        with pdfplumber.open(io.BytesIO(blob)) as pdf:
            if not pdf.pages:
                raise PdfIntegrityError("PDF contains zero readable pages")
            for page in pdf.pages:
                _ = page.width, page.height, page.objects
    except PdfIntegrityError:
        raise
    except Exception as exc:
        raise PdfIntegrityError(f"Incomplete or corrupted PDF structure: {exc}") from exc


def extract_pdf_text(file_path: Path) -> str:
    """Extract page-annotated text from a local text PDF file."""
    if not file_path.exists():
        raise PdfTextExtractionError(f"Local PDF file not found: {file_path}")

    try:
        header = file_path.read_bytes()[:5]
    except OSError as exc:
        raise PdfTextExtractionError(f"Failed to read local PDF file: {exc}") from exc

    if header != b"%PDF-":
        raise PdfTextExtractionError("Downloaded file is not a valid PDF header (%PDF-)")

    pages_out: list[str] = []
    try:
        with pdfplumber.open(str(file_path)) as pdf:
            for idx, page in enumerate(pdf.pages, start=1):
                raw_text = page.extract_text() or ""
                cleaned = normalize_text(raw_text)
                if cleaned:
                    pages_out.append(f"[{idx}쪽]\n{cleaned}")
    except Exception as exc:
        raise PdfTextExtractionError(f"PDF text parsing error: {exc}") from exc

    if not pages_out:
        raise PdfTextExtractionError("PDF contains no extractable text (possibly scanned image-only PDF)")

    return "\n\n".join(pages_out)

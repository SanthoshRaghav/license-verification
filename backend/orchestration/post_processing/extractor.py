"""Generic PDF text extraction shared by all websites."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import pypdf

from ..contract import PdfExtractionError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ExtractedPdf:
    """Raw text extracted from a PDF, without website-specific parsing."""

    text: str
    page_count: int


def extract_pdf_text(path: str | Path) -> ExtractedPdf:
    """Read a PDF and return text from all pages.

    A valid PDF header alone is not enough: at least one page must yield
    non-empty text. Encrypted, corrupt and textless PDFs are reported clearly
    so the pipeline can return a review outcome.
    """
    candidate = Path(path)
    if not candidate.is_file():
        raise PdfExtractionError("pdf_missing", "The downloaded PDF does not exist.")
    if candidate.stat().st_size == 0:
        raise PdfExtractionError("pdf_empty", "The downloaded PDF is empty.")

    try:
        with candidate.open("rb") as handle:
            if handle.read(5) != b"%PDF-":
                raise PdfExtractionError(
                    "pdf_invalid",
                    "The downloaded file is not a valid PDF.",
                )
    except OSError:
        raise PdfExtractionError("pdf_unreadable", "The PDF could not be read.") from None

    try:
        reader = pypdf.PdfReader(str(candidate))
    except Exception:
        raise PdfExtractionError("pdf_unreadable", "The PDF could not be read.") from None

    if reader.is_encrypted:
        raise PdfExtractionError(
            "pdf_encrypted",
            "The PDF is encrypted and cannot be processed.",
        )

    page_texts: list[str] = []
    try:
        for page in reader.pages:
            page_texts.append(page.extract_text() or "")
    except Exception:
        raise PdfExtractionError(
            "pdf_extraction_failed",
            "Text could not be extracted from the PDF.",
        ) from None

    text = "\n".join(page_texts).strip()
    if not text:
        raise PdfExtractionError(
            "pdf_no_text",
            "The PDF did not contain extractable text.",
        )

    return ExtractedPdf(text=text, page_count=len(reader.pages))

"""Conservative deterministic normalization for comparison."""

from __future__ import annotations

from dataclasses import fields
from datetime import datetime

from ..contract import SourceFields, VerificationRecord

_ROUTING_FIELDS = frozenset({"source_row_number", "website_url"})
_IDENTIFIER_FIELDS = frozenset({"license_number"})
_DATE_FORMATS = ("%m/%d/%Y", "%Y-%m-%d", "%m-%d-%Y")


def normalize_text(value: str) -> str:
    """Collapse whitespace and case-fold textual values."""
    return " ".join((value or "").split()).casefold()


def normalize_identifier(value: str) -> str:
    """Trim and case-fold identifiers without removing leading zeros."""
    return "".join((value or "").split()).upper()


def canonical_name(value: str) -> str | None:
    """Return a conservative given-names-then-surname canonical form.

    A single comma is treated as the source's ``SURNAME, GIVEN NAMES`` format
    and converted to given-names-then-surname order. Multiple commas are
    ambiguous. Tokens are case-folded and whitespace-collapsed, but initials,
    middle names, suffixes and genuinely different tokens are never discarded
    or equated. ``None`` means the name cannot be compared safely.
    """
    text = normalize_text(value)
    if not text or text.count(",") > 1:
        return None

    if "," in text:
        surname, remainder = text.split(",", 1)
        surname_tokens = surname.split()
        given_tokens = remainder.split()
        if not surname_tokens or not given_tokens:
            return None
        tokens = given_tokens + surname_tokens
    else:
        tokens = text.split()

    cleaned = [token.strip(".,") for token in tokens]
    cleaned = [token for token in cleaned if token]
    return " ".join(cleaned) if cleaned else None


def normalize_date(value: str) -> str:
    """Return an ISO date for supported date strings.

    Explicit ``N/A`` is a legitimate value and is compared literally. Blank
    cells remain blank. Unsupported date text raises ``ValueError`` so the
    comparator can return an uncertain field outcome instead of guessing.
    """
    text = normalize_text(value)
    if not text:
        return ""
    if text == "n/a":
        return "n/a"

    for date_format in _DATE_FORMATS:
        try:
            return datetime.strptime(text, date_format).date().isoformat()
        except ValueError:
            continue
    raise ValueError("unsupported date format")


def normalize_field(field_name: str, value: str) -> str:
    """Normalize one canonical field for comparison."""
    if field_name.endswith("_date"):
        return normalize_date(value)
    if field_name in _IDENTIFIER_FIELDS:
        return normalize_identifier(value)
    return normalize_text(value)


def _safe_normalize(field_name: str, value: str) -> str:
    """Normalize for reporting maps without hiding an invalid date format."""
    try:
        return normalize_field(field_name, value)
    except ValueError:
        return normalize_text(value)


def normalize_record(record: VerificationRecord) -> dict[str, str]:
    """Return normalized supplied-input fields for comparison."""
    return {
        field.name: _safe_normalize(field.name, getattr(record, field.name))
        for field in fields(record)
        if field.name not in _ROUTING_FIELDS
    }


def normalize_source_fields(source: SourceFields) -> dict[str, str]:
    """Return normalized source fields for comparison."""
    return {
        field.name: _safe_normalize(field.name, getattr(source, field.name))
        for field in fields(source)
    }

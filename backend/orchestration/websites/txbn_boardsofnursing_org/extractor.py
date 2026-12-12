"""Texas Board of Nursing report field extraction.

This module understands only the Texas report layout. It does not import
Pydoll or any browser engine, and it does not perform comparisons.
"""

from __future__ import annotations

import re

from ...contract import SourceExtractionError, SourceFields

_TABLE_HEADER = "Board of Nursing - Temporary and Permanent (Post Exam) Licenses"
_TABLE_END_MARKERS = (
    "License type information",
    "Nurse Licensure Compact (NLC) information",
)
_LICENSE_TYPE_LABELS = (
    "6 month APRN Permit",
    "APRN-CNM",
    "APRN-CNP",
    "APRN-CNS",
    "APRN-CRNA",
    "LVN/LPN",
    "Refresher Permit",
    "RN",
)
_TYPE_PATTERN = re.compile(
    "(?<![A-Za-z0-9])("
    + "|".join(
        re.escape(label)
        for label in sorted(_LICENSE_TYPE_LABELS, key=len, reverse=True)
    )
    + ")(?![A-Za-z0-9])",
    flags=re.IGNORECASE,
)
_DATE_PATTERN = re.compile(
    r"(?P<original>\d{2}/\d{2}/\d{4})\s+"
    r"(?P<expiration>\d{2}/\d{2}/\d{4}|N/A)\s+"
    r"(?P<compact>N/A|[A-Za-z][A-Za-z /-]*)\s*$"
)
_NCSBN_PATTERN = re.compile(r"\[NCSBN ID:\s*(\d+)\]")


def extract_texas_source_fields(text: str) -> SourceFields:
    """Map the actual Texas report text to the shared source-data model."""
    normalized = " ".join((text or "").split())
    if not normalized:
        raise SourceExtractionError(
            "source_text_empty",
            "The source report text is empty.",
        )

    ncsbn_ids = set(_NCSBN_PATTERN.findall(normalized))
    if len(ncsbn_ids) > 1:
        raise SourceExtractionError(
            "ambiguous_identity",
            "The report contains multiple NCSBN identifiers.",
        )

    section_start = normalized.find(_TABLE_HEADER)
    if section_start < 0:
        raise SourceExtractionError(
            "source_table_missing",
            "The Texas license table was not found in the report.",
        )

    if normalized.count(_TABLE_HEADER) > 1:
        raise SourceExtractionError(
            "ambiguous_license_sections",
            "The report contains multiple Texas license sections.",
        )

    section_end = len(normalized)
    for marker in _TABLE_END_MARKERS:
        marker_index = normalized.find(marker, section_start)
        if marker_index >= 0:
            section_end = min(section_end, marker_index)

    section = normalized[section_start:section_end].strip()
    if section.count("Compact Status") > 1:
        raise SourceExtractionError(
            "ambiguous_license_sections",
            "The report contains multiple Texas compact-status tables.",
        )

    row_start = section.find("Compact Status")
    if row_start < 0:
        raise SourceExtractionError(
            "source_table_unparsed",
            "The Texas license table header was not understood.",
        )

    row = section[row_start + len("Compact Status") :].strip()
    if not row:
        raise SourceExtractionError(
            "source_row_missing",
            "The Texas license table did not contain a data row.",
        )

    if len(re.findall(r"\d{2}/\d{2}/\d{4}", row)) > 2:
        raise SourceExtractionError(
            "ambiguous_license_rows",
            "The Texas report contains more than one license row.",
        )

    date_match = _DATE_PATTERN.search(row)
    if date_match is None:
        raise SourceExtractionError(
            "source_row_unparsed",
            "The Texas license row dates or status could not be read.",
        )

    prefix = row[: date_match.start()].strip()
    if "," not in prefix:
        raise SourceExtractionError(
            "source_name_unparsed",
            "The Texas name-on-license field could not be read.",
        )

    last_name, remainder = prefix.split(",", 1)
    last_name = last_name.strip()
    remainder = remainder.strip()
    type_matches = list(_TYPE_PATTERN.finditer(remainder))
    if not type_matches:
        raise SourceExtractionError(
            "source_license_type_missing",
            "The Texas license type could not be read.",
        )
    if len(type_matches) > 1:
        raise SourceExtractionError(
            "ambiguous_license_rows",
            "The Texas report contains more than one license type in the row.",
        )

    type_match = type_matches[0]
    given_names = remainder[: type_match.start()].strip()
    if not given_names:
        raise SourceExtractionError(
            "source_name_unparsed",
            "The Texas given names could not be read.",
        )

    after_type = remainder[type_match.end() :].strip()
    after_type_parts = after_type.split(maxsplit=1)
    if not after_type_parts:
        raise SourceExtractionError(
            "source_license_number_missing",
            "The Texas license number could not be read.",
        )

    given_name_parts = given_names.split(maxsplit=1)
    first_name = given_name_parts[0]
    middle_name = given_name_parts[1] if len(given_name_parts) > 1 else ""
    license_number = after_type_parts[0]
    license_status = after_type_parts[1] if len(after_type_parts) > 1 else ""

    return SourceFields(
        name_on_license=f"{last_name}, {given_names}",
        full_name=f"{given_names} {last_name}",
        first_name=first_name,
        middle_name=middle_name,
        last_name=last_name,
        license_number=license_number,
        license_type=type_match.group(1),
        license_status=license_status,
        original_issue_date=date_match.group("original"),
        current_issue_date=_extract_labeled_date(
            normalized,
            "Current Issue Date",
            "ambiguous_current_issue_date",
        ),
        current_expiration_date=date_match.group("expiration"),
        compact_status=date_match.group("compact"),
        ncsbn_id=next(iter(ncsbn_ids), ""),
    )


def _extract_labeled_date(normalized: str, label: str, code: str) -> str:
    """Extract a date explicitly labelled in the report, or return empty."""
    pattern = re.compile(
        rf"{re.escape(label)}\s*:?\s*(\d{{2}}/\d{{2}}/\d{{4}})",
        flags=re.IGNORECASE,
    )
    values = sorted(set(pattern.findall(normalized)))
    if len(values) > 1:
        raise SourceExtractionError(
            code,
            f"The report contains multiple {label} values.",
        )
    return values[0] if values else ""

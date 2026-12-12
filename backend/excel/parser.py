"""Generic Excel workbook parsing.

This module performs workbook I/O, header mapping and value normalization
only. It does not resolve websites, apply Texas rules, or import browser /
provider code.
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from .models import ParsedExcelRow, ParsedExcelWorkbook

DEFAULT_SHEET_NAME = "Records"

_HEADER_FIELDS = {
    "website url": "website_url",
    "first name": "first_name",
    "last name": "last_name",
    "license number": "license_number",
    "license type": "license_type",
}
_OPTIONAL_HEADER_FIELDS = {
    "full name": "full_name",
    "name on license": "name_on_license",
    "license status": "license_status",
    "original issue date": "original_issue_date",
    "current issue date": "current_issue_date",
    "current expiration date": "current_expiration_date",
    "compact status": "compact_status",
}
_ALL_HEADER_FIELDS = {**_HEADER_FIELDS, **_OPTIONAL_HEADER_FIELDS}
_REQUIRED_HEADERS = tuple(_HEADER_FIELDS)


class ExcelParseError(ValueError):
    """Raised when the workbook cannot be read or has an invalid structure."""


def _normalize_text(value: object) -> str:
    """Return trimmed, whitespace-collapsed text for a cell value.

    Text identifiers are preserved. For numeric cells, the best available
    representation is used; leading zeros already lost by Excel cannot be
    recovered.
    """
    if value is None:
        return ""
    if isinstance(value, bool):
        text = "TRUE" if value else "FALSE"
    elif isinstance(value, float) and value.is_integer():
        text = str(int(value))
    else:
        text = str(value)
    return " ".join(text.split())


def _normalize_cell(value: object) -> str:
    """Normalize a cell while keeping Excel dates as ISO date strings.

    Numeric license cells cannot recover leading zeros already discarded by
    Excel; text cells and identifiers preserve leading zeros.
    """
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return _normalize_text(value)


def _normalize_header(value: object) -> str:
    return _normalize_text(value).lower()


def parse_license_workbook(
    path: str | Path,
    *,
    sheet_name: str = DEFAULT_SHEET_NAME,
) -> ParsedExcelWorkbook:
    """Parse the approved workbook schema into normalized rows.

    The header row is row 1. The optional ``Full Name`` column is recognized
    for future websites; unknown columns are ignored. Missing or duplicate
    required columns raise ``ExcelParseError``. All rows in the used worksheet
    range are preserved, including blank rows, so downstream validation can
    account for every source row.
    """
    workbook_path = Path(path)
    if not workbook_path.is_file():
        raise ExcelParseError(f"Excel workbook not found: {workbook_path.name}.")

    try:
        workbook = load_workbook(
            filename=workbook_path,
            data_only=True,
            keep_links=False,
        )
    except (InvalidFileException, BadZipFile, OSError, ValueError):
        raise ExcelParseError("Could not read Excel workbook.") from None

    try:
        if sheet_name not in workbook.sheetnames:
            raise ExcelParseError(f"Worksheet not found: {sheet_name}.")

        worksheet = workbook[sheet_name]
        if worksheet.max_row < 1:
            raise ExcelParseError("Excel workbook is empty.")

        header_cells = [
            worksheet.cell(row=1, column=column).value
            for column in range(1, worksheet.max_column + 1)
        ]
        if not any(_normalize_header(value) for value in header_cells):
            raise ExcelParseError("Excel workbook is empty.")

        header_indexes: dict[str, int] = {}
        for index, raw_header in enumerate(header_cells):
            header = _normalize_header(raw_header)
            if not header:
                continue
            if header in header_indexes:
                raise ExcelParseError(f"Duplicate column: {header}.")
            header_indexes[header] = index

        missing_headers = [
            header for header in _REQUIRED_HEADERS if header not in header_indexes
        ]
        if missing_headers:
            raise ExcelParseError(
                "Missing required column(s): " + ", ".join(missing_headers) + "."
            )

        rows: list[ParsedExcelRow] = []
        for row_number in range(2, worksheet.max_row + 1):
            values: dict[str, str] = {}
            for header, field in _ALL_HEADER_FIELDS.items():
                index = header_indexes.get(header)
                values[field] = (
                    _normalize_cell(
                        worksheet.cell(row=row_number, column=index + 1).value
                    )
                    if index is not None
                    else ""
                )

            rows.append(ParsedExcelRow(row_number=row_number, **values))

        return ParsedExcelWorkbook(sheet_name=sheet_name, rows=tuple(rows))
    finally:
        workbook.close()

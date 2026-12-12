"""Generic Excel row models.

These models contain workbook data only. Website resolution and Texas-specific
validation live outside this package.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ParsedExcelRow:
    """One normalized workbook data row with its original source row number."""

    row_number: int
    website_url: str
    first_name: str
    last_name: str
    license_number: str
    license_type: str
    full_name: str = ""
    name_on_license: str = ""
    license_status: str = ""
    original_issue_date: str = ""
    current_issue_date: str = ""
    current_expiration_date: str = ""
    compact_status: str = ""


@dataclass(frozen=True)
class ParsedExcelWorkbook:
    """All data rows from the selected worksheet, in source order."""

    sheet_name: str
    rows: tuple[ParsedExcelRow, ...]

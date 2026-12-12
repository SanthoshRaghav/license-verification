"""Shared mapping from parsed Excel rows to orchestration records."""

from __future__ import annotations

from ..excel.models import ParsedExcelRow
from .contract import VerificationRecord


def record_from_excel_row(row: ParsedExcelRow) -> VerificationRecord:
    """Map one normalized workbook row to the common orchestration record."""
    return VerificationRecord(
        source_row_number=row.row_number,
        website_url=row.website_url,
        first_name=row.first_name,
        last_name=row.last_name,
        license_number=row.license_number,
        license_type=row.license_type,
        full_name=row.full_name,
        name_on_license=row.name_on_license,
        license_status=row.license_status,
        original_issue_date=row.original_issue_date,
        current_issue_date=row.current_issue_date,
        current_expiration_date=row.current_expiration_date,
        compact_status=row.compact_status,
    )

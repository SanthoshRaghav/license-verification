"""Step 1 batch preparation.

This module composes the generic Excel parser, the offline website resolver
and the Texas-specific validator. It stops at validated search requests and
row-level issues: it never opens a browser or makes a network request.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from .excel.parser import DEFAULT_SHEET_NAME, parse_license_workbook
from .sites.resolver import WebsiteResolutionStatus, resolve_website
from .sites.texas_board.validator import (
    SearchMethod,
    TexasSearchRequest,
    validate_texas_search,
)


class RowStatus(str, Enum):
    VALID = "VALID"
    INVALID_SEARCH_INPUT = "INVALID_SEARCH_INPUT"
    MISSING_WEBSITE_URL = "MISSING_WEBSITE_URL"
    INVALID_WEBSITE_URL = "INVALID_WEBSITE_URL"
    UNSUPPORTED_SITE = "UNSUPPORTED_SITE"


@dataclass(frozen=True)
class RowIssue:
    field: str
    code: str
    message: str


@dataclass(frozen=True)
class PreparedRow:
    source_row_number: int
    website_url: str
    resolved_website_id: str | None
    status: RowStatus
    search_request: TexasSearchRequest | None
    issues: tuple[RowIssue, ...]

    @property
    def search_method(self) -> SearchMethod | None:
        return self.search_request.search_method if self.search_request else None


@dataclass(frozen=True)
class PreparedBatch:
    sheet_name: str
    rows: tuple[PreparedRow, ...]

    @property
    def total_count(self) -> int:
        return len(self.rows)

    @property
    def valid_count(self) -> int:
        return sum(1 for row in self.rows if row.status == RowStatus.VALID)

    @property
    def invalid_count(self) -> int:
        return self.total_count - self.valid_count

    @property
    def valid_requests(self) -> tuple[TexasSearchRequest, ...]:
        return tuple(
            row.search_request
            for row in self.rows
            if row.search_request is not None
        )

    @property
    def rejected_rows(self) -> tuple[PreparedRow, ...]:
        return tuple(row for row in self.rows if row.status != RowStatus.VALID)


_SITE_STATUS_TO_ROW_STATUS = {
    WebsiteResolutionStatus.MISSING: RowStatus.MISSING_WEBSITE_URL,
    WebsiteResolutionStatus.INVALID: RowStatus.INVALID_WEBSITE_URL,
    WebsiteResolutionStatus.UNSUPPORTED: RowStatus.UNSUPPORTED_SITE,
}


def prepare_texas_search_batch(
    workbook_path: str | Path,
    *,
    sheet_name: str = DEFAULT_SHEET_NAME,
) -> PreparedBatch:
    """Prepare validated Texas search requests and rejected-row issues."""
    parsed = parse_license_workbook(workbook_path, sheet_name=sheet_name)
    prepared_rows: list[PreparedRow] = []

    for source_row in parsed.rows:
        resolution = resolve_website(source_row.website_url)

        if resolution.status != WebsiteResolutionStatus.RESOLVED:
            issue = RowIssue(
                field="website_url",
                code=(
                    resolution.error_code.value
                    if resolution.error_code is not None
                    else "website_resolution_failed"
                ),
                message=(
                    resolution.error_message
                    or "Website URL could not be resolved."
                ),
            )
            prepared_rows.append(
                PreparedRow(
                    source_row_number=source_row.row_number,
                    website_url=resolution.source_url,
                    resolved_website_id=None,
                    status=_SITE_STATUS_TO_ROW_STATUS[resolution.status],
                    search_request=None,
                    issues=(issue,),
                )
            )
            continue

        validation = validate_texas_search(
            first_name=source_row.first_name,
            last_name=source_row.last_name,
            license_number=source_row.license_number,
            license_type=source_row.license_type,
        )
        website_url = resolution.normalized_url or resolution.source_url

        if validation.valid and validation.request is not None:
            prepared_rows.append(
                PreparedRow(
                    source_row_number=source_row.row_number,
                    website_url=website_url,
                    resolved_website_id=resolution.website_id,
                    status=RowStatus.VALID,
                    search_request=validation.request,
                    issues=(),
                )
            )
            continue

        issues = tuple(
            RowIssue(
                field=issue.field,
                code=issue.code.value,
                message=issue.message,
            )
            for issue in validation.issues
        )
        prepared_rows.append(
            PreparedRow(
                source_row_number=source_row.row_number,
                website_url=website_url,
                resolved_website_id=resolution.website_id,
                status=RowStatus.INVALID_SEARCH_INPUT,
                search_request=None,
                issues=issues,
            )
        )

    return PreparedBatch(sheet_name=parsed.sheet_name, rows=tuple(prepared_rows))

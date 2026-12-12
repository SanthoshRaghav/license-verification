"""Generic execution coordinator foundation for prepared verification requests.

This module owns sequential orchestration and browser-session lifetime only.
Website-specific interaction, extraction and result interpretation belong to a
website handler supplied by Step 2B.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Generic, Protocol, TypeVar

from .automation.contract import BrowserSession
from .config import load_config
from .excel.parser import DEFAULT_SHEET_NAME
from .providers.contract import CleanupOutcome
from .providers.selector import create_provider
from .sites.texas_board.validator import TexasSearchRequest
from .verification_requests import (
    PreparedBatch,
    PreparedRow,
    RowStatus,
    prepare_texas_search_batch,
)

HandlerResultT = TypeVar("HandlerResultT")


class WebsiteHandler(Protocol[HandlerResultT]):
    """Website-specific execution boundary supplied by Step 2B."""

    async def execute(
        self,
        request: TexasSearchRequest,
        session: BrowserSession,
    ) -> HandlerResultT:
        """Execute one validated request using the shared browser session."""


@dataclass(frozen=True)
class ExecutedRow(Generic[HandlerResultT]):
    """One prepared row and, when valid/executed, its handler result."""

    prepared_row: PreparedRow
    executed: bool
    handler_result: HandlerResultT | None

    @property
    def source_row_number(self) -> int:
        return self.prepared_row.source_row_number


@dataclass(frozen=True)
class ExecutedBatch(Generic[HandlerResultT]):
    """All source rows in order, with rejected rows preserved."""

    prepared_batch: PreparedBatch
    rows: tuple[ExecutedRow[HandlerResultT], ...]
    session_opened: bool
    cleanup_outcome: CleanupOutcome

    @property
    def total_count(self) -> int:
        return len(self.rows)

    @property
    def executed_count(self) -> int:
        return sum(1 for row in self.rows if row.executed)

    @property
    def rejected_count(self) -> int:
        return self.total_count - self.executed_count


async def execute_prepared_batch(
    prepared_batch: PreparedBatch,
    handler: WebsiteHandler[HandlerResultT],
) -> ExecutedBatch[HandlerResultT]:
    """Execute valid rows sequentially through one shared browser session.

    Rejected rows never open a browser and are preserved in source order.
    Handler exceptions propagate; no retry, continuation or per-row failure
    taxonomy is defined at this foundation stage.
    """
    if not prepared_batch.valid_requests:
        return ExecutedBatch(
            prepared_batch=prepared_batch,
            rows=tuple(
                ExecutedRow(
                    prepared_row=row,
                    executed=False,
                    handler_result=None,
                )
                for row in prepared_batch.rows
            ),
            session_opened=False,
            cleanup_outcome=CleanupOutcome.NOT_REQUIRED,
        )

    settings = load_config()
    provider = create_provider(settings.browser_provider)

    executed_rows: list[ExecutedRow[HandlerResultT]] = []
    async with provider.open_session() as session:
        for prepared_row in prepared_batch.rows:
            if (
                prepared_row.status != RowStatus.VALID
                or prepared_row.search_request is None
            ):
                executed_rows.append(
                    ExecutedRow(
                        prepared_row=prepared_row,
                        executed=False,
                        handler_result=None,
                    )
                )
                continue

            result = await handler.execute(
                prepared_row.search_request,
                session,
            )
            executed_rows.append(
                ExecutedRow(
                    prepared_row=prepared_row,
                    executed=True,
                    handler_result=result,
                )
            )

        cleanup_outcome = session.cleanup_outcome

    return ExecutedBatch(
        prepared_batch=prepared_batch,
        rows=tuple(executed_rows),
        session_opened=True,
        cleanup_outcome=cleanup_outcome,
    )


async def execute_verification_batch(
    workbook_path: str | Path,
    handler: WebsiteHandler[HandlerResultT],
    *,
    sheet_name: str = DEFAULT_SHEET_NAME,
) -> ExecutedBatch[HandlerResultT]:
    """Prepare the workbook then execute it through the generic coordinator."""
    prepared_batch = prepare_texas_search_batch(
        workbook_path,
        sheet_name=sheet_name,
    )
    return await execute_prepared_batch(prepared_batch, handler)

"""Minimal local entry point for the orchestration vertical slice.

Run from the repository root:

    python -m backend.orchestration.run_local --workbook path/to/records.xlsx
"""

from __future__ import annotations

import argparse
import asyncio
import logging
from pathlib import Path

from ..excel.parser import ExcelParseError, parse_license_workbook
from .contract import ConfigurationError
from .orchestrator import Orchestrator, load_orchestration_config
from .records import record_from_excel_row

logger = logging.getLogger(__name__)


async def _run(workbook_path: Path, sheet_name: str) -> int:
    config = load_orchestration_config()
    orchestrator = Orchestrator(config)
    workbook = parse_license_workbook(workbook_path, sheet_name=sheet_name)
    records = [record_from_excel_row(row) for row in workbook.rows]
    outcomes = await orchestrator.process_batch(records)

    print("\nOrchestration results")
    print("=" * 80)
    for outcome in outcomes:
        print(
            f"Row {outcome.source_row_number}: {outcome.status.value} "
            f"(engine={outcome.engine or '-'}, review={outcome.review_required}, "
            f"duration={outcome.duration_seconds:.2f}s)"
        )
        print(f"  Final outcome: {outcome.verification_outcome.value}")
        print(f"  {outcome.message}")
        for issue in outcome.validation_errors:
            print(f"    {issue.field}: {issue.message} ({issue.code})")
        if outcome.pdf_path is not None:
            size = outcome.pdf_path.stat().st_size if outcome.pdf_path.is_file() else 0
            print(f"  PDF: {outcome.pdf_path} ({size} bytes)")
        if outcome.post_processing is not None:
            result = outcome.post_processing
            print(f"  Post-processing: {result.status.value} ({result.message})")
            for comparison in result.comparisons:
                note = f" — {comparison.note}" if comparison.note else ""
                print(f"    {comparison.field}: {comparison.outcome.value}{note}")
            print(f"  Verification: {outcome.verification_status.value}")
            if outcome.review_reason:
                print(f"  Review reason: {outcome.review_reason}")
    print("=" * 80)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run the mixed-engine orchestration POC on an Excel workbook."
    )
    parser.add_argument("--workbook", required=True, type=Path)
    parser.add_argument("--sheet", default="Records")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    # Pydoll's INFO logs are useful during development but too verbose for the
    # orchestration execution log.
    logging.getLogger("pydoll").setLevel(logging.WARNING)

    try:
        return asyncio.run(_run(args.workbook, args.sheet))
    except ConfigurationError as exc:
        logger.error("Configuration error: %s", exc)
        return 2
    except ExcelParseError as exc:
        logger.error("Excel input error: %s", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

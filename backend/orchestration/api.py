"""FastAPI orchestration REST and SSE routes."""

from __future__ import annotations

import tempfile
from pathlib import Path

from fastapi import APIRouter, File, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import StreamingResponse

from ..excel.parser import ExcelParseError, parse_license_workbook
from .contract import ConfigurationError
from .orchestrator import load_orchestration_config
from .records import record_from_excel_row
from .runs import (
    InvalidRunStateError,
    RunConflictError,
    RunManager,
    RunNotFoundError,
)

router = APIRouter(prefix="/api/orchestration", tags=["orchestration"])

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
_UPLOAD_CHUNK_BYTES = 1024 * 1024


def _manager(request: Request) -> RunManager:
    manager = getattr(request.app.state, "run_manager", None)
    if manager is None:
        raise HTTPException(
            status_code=503,
            detail="Orchestration run manager is not available.",
        )
    return manager


def _not_found(run_id: str) -> HTTPException:
    return HTTPException(status_code=404, detail=f"Unknown run ID: {run_id}.")


@router.post("/runs", status_code=201)
async def create_run(
    request: Request,
    file: UploadFile = File(..., description="Excel .xlsx workbook"),
) -> dict[str, object]:
    """Parse an uploaded workbook and create a READY run without starting it."""
    manager = _manager(request)
    try:
        config = load_orchestration_config()
    except ConfigurationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None

    if file.filename and not file.filename.lower().endswith(".xlsx"):
        raise HTTPException(
            status_code=400,
            detail="Upload a supported .xlsx workbook.",
        )

    try:
        with tempfile.TemporaryDirectory(prefix="orchestration-upload-") as temp_dir:
            temporary_path = Path(temp_dir) / "workbook.xlsx"
            total_bytes = 0
            try:
                with temporary_path.open("wb") as destination:
                    while True:
                        chunk = await file.read(_UPLOAD_CHUNK_BYTES)
                        if not chunk:
                            break
                        total_bytes += len(chunk)
                        if total_bytes > MAX_UPLOAD_BYTES:
                            raise HTTPException(
                                status_code=413,
                                detail="Workbook exceeds the 10 MB upload limit.",
                            )
                        destination.write(chunk)
            except HTTPException:
                raise
            except OSError:
                raise HTTPException(
                    status_code=400,
                    detail="The uploaded workbook could not be read.",
                ) from None

            if total_bytes == 0:
                raise HTTPException(status_code=400, detail="Workbook is empty.")

            try:
                workbook = parse_license_workbook(temporary_path)
            except ExcelParseError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from None
    finally:
        await file.close()

    records = [record_from_excel_row(row) for row in workbook.rows]
    run = manager.create_run(records, config)
    return run.snapshot()


@router.post("/runs/{run_id}/start", status_code=202)
async def start_run(run_id: str, request: Request) -> dict[str, object]:
    """Start an existing READY run and return promptly."""
    manager = _manager(request)
    try:
        run = manager.start_run(run_id)
    except RunNotFoundError:
        raise _not_found(run_id) from None
    except (RunConflictError, InvalidRunStateError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    return run.snapshot()


@router.get("/runs/{run_id}")
async def get_run(run_id: str, request: Request) -> dict[str, object]:
    """Return the current run snapshot and available structured results."""
    manager = _manager(request)
    try:
        run = manager.get_run(run_id)
    except RunNotFoundError:
        raise _not_found(run_id) from None
    return run.snapshot()


@router.post("/runs/{run_id}/stop", status_code=202)
async def stop_run(run_id: str, request: Request) -> dict[str, object]:
    """Request cooperative stop at the next record boundary."""
    manager = _manager(request)
    try:
        run = manager.stop_run(run_id)
    except RunNotFoundError:
        raise _not_found(run_id) from None
    except InvalidRunStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    return run.snapshot()


@router.get("/runs/{run_id}/events")
async def stream_events(
    run_id: str,
    request: Request,
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    after: int = Query(default=0, ge=0),
) -> StreamingResponse:
    """Stream activity and result events for one run."""
    manager = _manager(request)
    try:
        run = manager.get_run(run_id)
    except RunNotFoundError:
        raise _not_found(run_id) from None

    cursor = after
    if last_event_id is not None:
        try:
            cursor = int(last_event_id)
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail="Last-Event-ID must be an integer.",
            ) from None
        if cursor < 0:
            raise HTTPException(
                status_code=400,
                detail="Last-Event-ID must be non-negative.",
            )

    return StreamingResponse(
        run.stream(cursor),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )

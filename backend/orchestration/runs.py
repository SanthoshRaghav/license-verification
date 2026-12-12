"""In-memory orchestration run state, event history and SSE delivery."""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, AsyncIterator, Sequence
from uuid import uuid4

from .contract import (
    ActivityEvent,
    VerificationOutcome,
    VerificationOutcomeCode,
    VerificationRecord,
)
from .orchestrator import OrchestrationConfig, Orchestrator

logger = logging.getLogger(__name__)

SSE_HEARTBEAT_SECONDS = 15.0
_TERMINAL_EVENTS = frozenset({"batch_completed", "batch_stopped", "batch_failed"})


class RunStatus(str, Enum):
    READY = "READY"
    RUNNING = "RUNNING"
    STOP_REQUESTED = "STOP_REQUESTED"
    COMPLETED = "COMPLETED"
    STOPPED = "STOPPED"
    FAILED = "FAILED"


class RunNotFoundError(LookupError):
    """Raised when a run ID is unknown."""


class InvalidRunStateError(RuntimeError):
    """Raised when a lifecycle operation is not valid for the current state."""


class RunConflictError(RuntimeError):
    """Raised when another run is already active."""


@dataclass(frozen=True)
class StreamEvent:
    """One retained SSE event for a run."""

    sequence: int
    event: str
    data: dict[str, Any]

    def to_sse(self) -> str:
        payload = json.dumps(self.data, ensure_ascii=False, separators=(",", ":"))
        return f"id: {self.sequence}\nevent: {self.event}\ndata: {payload}\n\n"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _public_result(outcome: VerificationOutcome) -> dict[str, Any]:
    """Return a public outcome without absolute server paths."""
    result = outcome.as_dict()
    pdf_path = result.pop("pdf_path", None)
    result["pdf_filename"] = Path(pdf_path).name if pdf_path else None
    result["pdf_available"] = bool(pdf_path)
    return result


class RunState:
    """One uploaded workbook run and its retained event history."""

    def __init__(
        self,
        records: Sequence[VerificationRecord],
        config: OrchestrationConfig,
    ) -> None:
        self.run_id = uuid4().hex
        self.records = tuple(records)
        self.config = config
        self.status = RunStatus.READY
        self.created_at = _utc_now()
        self.started_at: str | None = None
        self.finished_at: str | None = None
        self.error: str | None = None

        self._outcomes: list[VerificationOutcome] = []
        self._events: list[StreamEvent] = []
        self._event_signal = asyncio.Event()
        self._sequence = 0
        self._stop_requested = False
        self._terminal_emitted = False
        self._task: asyncio.Task[None] | None = None

    @property
    def record_count(self) -> int:
        return len(self.records)

    @property
    def processed_count(self) -> int:
        return len(self._outcomes)

    @property
    def unprocessed_count(self) -> int:
        return max(self.record_count - self.processed_count, 0)

    @property
    def stop_requested(self) -> bool:
        return self._stop_requested

    @property
    def outcomes(self) -> tuple[VerificationOutcome, ...]:
        return tuple(self._outcomes)

    @property
    def is_terminal(self) -> bool:
        return self.status in {
            RunStatus.COMPLETED,
            RunStatus.STOPPED,
            RunStatus.FAILED,
        }

    def start(self) -> None:
        if self.status is not RunStatus.READY:
            raise InvalidRunStateError("Only a READY run can be started.")
        self.status = RunStatus.RUNNING
        self.started_at = _utc_now()
        self._append_activity("run_started", "Run started.")

    def request_stop(self) -> None:
        if self.status is RunStatus.READY:
            self._stop_requested = True
            self.status = RunStatus.STOPPED
            self.finished_at = _utc_now()
            self._finish_terminal("batch_stopped", "Run stopped before execution.")
            return
        if self.status is RunStatus.RUNNING:
            self._stop_requested = True
            self.status = RunStatus.STOP_REQUESTED
            self._append_activity(
                "stop_requested",
                "Stop requested; the current record will finish before the run stops.",
            )
            return
        if self.status is RunStatus.STOP_REQUESTED:
            return
        raise InvalidRunStateError(
            f"Run {self.run_id} is already terminal ({self.status.value})."
        )

    def mark_completed(self) -> None:
        if self.is_terminal:
            return
        self.status = RunStatus.COMPLETED
        self.finished_at = _utc_now()
        self._finish_terminal("batch_completed", "Run completed.")

    def mark_stopped(self, message: str = "Run stopped by user.") -> None:
        if self._terminal_emitted:
            return
        self.status = RunStatus.STOPPED
        self.finished_at = _utc_now()
        self._finish_terminal("batch_stopped", message)

    def mark_failed(self, message: str = "The run failed unexpectedly.") -> None:
        if self._terminal_emitted:
            return
        self.status = RunStatus.FAILED
        self.error = message
        self.finished_at = _utc_now()
        self._finish_terminal("batch_failed", message)

    def on_activity(self, event: ActivityEvent) -> None:
        payload: dict[str, Any] = {
            "stage": event.stage,
            "message": event.message,
        }
        if event.source_row_number is not None:
            payload["source_row_number"] = event.source_row_number
        self._append_event("activity_log", payload)

    def on_record(
        self,
        record: VerificationRecord,
        outcome: VerificationOutcome,
    ) -> None:
        self._outcomes.append(outcome)
        self._append_event(
            "verification_result",
            {
                "source_row_number": outcome.source_row_number,
                "result": _public_result(outcome),
            },
        )

    def snapshot(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "status": self.status.value,
            "mode": self.config.mode,
            **self._summary(),
            "results": [_public_result(outcome) for outcome in self._outcomes],
            "error": self.error,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "last_event_id": self._sequence,
            "events_url": f"/api/orchestration/runs/{self.run_id}/events",
        }

    async def stream(self, after_sequence: int = 0) -> AsyncIterator[str]:
        """Replay history and then deliver live events without gaps."""
        index = max(after_sequence, 0)
        while True:
            if index < len(self._events):
                event = self._events[index]
                index += 1
                yield event.to_sse()
                if event.event in _TERMINAL_EVENTS:
                    return
                continue

            if self._terminal_emitted:
                return

            self._event_signal.clear()
            if index < len(self._events):
                continue

            try:
                await asyncio.wait_for(
                    self._event_signal.wait(),
                    timeout=SSE_HEARTBEAT_SECONDS,
                )
            except asyncio.TimeoutError:
                yield ": keep-alive\n\n"

    def _append_activity(self, stage: str, message: str) -> None:
        self._append_event(
            "activity_log",
            {
                "stage": stage,
                "message": message,
            },
        )

    def _append_event(self, event: str, payload: dict[str, Any]) -> None:
        self._sequence += 1
        self._events.append(
            StreamEvent(
                sequence=self._sequence,
                event=event,
                data={
                    "run_id": self.run_id,
                    "sequence": self._sequence,
                    "timestamp": _utc_now(),
                    **payload,
                },
            )
        )
        self._event_signal.set()

    def _status_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for outcome in self._outcomes:
            key = outcome.status.value
            counts[key] = counts.get(key, 0) + 1
        return dict(sorted(counts.items()))

    def _summary(self) -> dict[str, Any]:
        outcome_counts = {
            code.value: 0 for code in VerificationOutcomeCode
        }
        for outcome in self._outcomes:
            outcome_counts[outcome.verification_outcome.value] += 1

        review_required_count = sum(
            1 for outcome in self._outcomes if outcome.review_required
        )
        successful_count = (
            outcome_counts[VerificationOutcomeCode.VERIFIED.value]
            + outcome_counts[VerificationOutcomeCode.RECORD_FOUND.value]
        )
        return {
            "record_count": self.record_count,
            "processed_count": self.processed_count,
            "unprocessed_count": self.unprocessed_count,
            "status_counts": self._status_counts(),
            "review_required_count": review_required_count,
            "input_validation_error_count": sum(
                1
                for outcome in self._outcomes
                if outcome.status.value == "INPUT_VALIDATION_ERROR"
            ),
            "pdf_downloaded_count": sum(
                1
                for outcome in self._outcomes
                if outcome.status.value == "PDF_DOWNLOADED"
            ),
            "verification_outcome_counts": outcome_counts,
            "successful_count": successful_count,
            "discrepancy_count": outcome_counts[
                VerificationOutcomeCode.DISCREPANCY_FOUND.value
            ],
            "needs_human_review_count": outcome_counts[
                VerificationOutcomeCode.NEEDS_HUMAN_REVIEW.value
            ],
        }

    def _finish_terminal(self, event: str, message: str) -> None:
        if self._terminal_emitted:
            return
        self._terminal_emitted = True
        self._append_event(
            event,
            {
                "status": self.status.value,
                "message": message,
                "summary": self._summary(),
            },
        )


class RunManager:
    """Local in-memory run lifecycle and single-active-run coordinator."""

    def __init__(self) -> None:
        self._runs: dict[str, RunState] = {}
        self._active_run_id: str | None = None
        self._active_task: asyncio.Task[None] | None = None

    def create_run(
        self,
        records: Sequence[VerificationRecord],
        config: OrchestrationConfig,
    ) -> RunState:
        run = RunState(records, config)
        self._runs[run.run_id] = run
        return run

    def get_run(self, run_id: str) -> RunState:
        run = self._runs.get(run_id)
        if run is None:
            raise RunNotFoundError(f"Unknown run ID: {run_id}.")
        return run

    def start_run(self, run_id: str) -> RunState:
        run = self.get_run(run_id)
        if run.status is not RunStatus.READY:
            raise InvalidRunStateError(
                f"Run {run_id} cannot start from state {run.status.value}."
            )

        if self._active_run_id is not None:
            active = self._runs.get(self._active_run_id)
            if active is not None and not active.is_terminal:
                raise RunConflictError(
                    "Another orchestration run is already active."
                )
            self._active_run_id = None
            self._active_task = None

        run.start()
        self._active_run_id = run.run_id
        run._task = asyncio.create_task(self._execute(run))
        self._active_task = run._task
        return run

    def stop_run(self, run_id: str) -> RunState:
        run = self.get_run(run_id)
        run.request_stop()
        return run

    async def shutdown(self) -> None:
        task = self._active_task
        if task is not None and not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    async def _execute(self, run: RunState) -> None:
        try:
            orchestrator = Orchestrator(
                run.config,
                activity_callback=run.on_activity,
            )
            await orchestrator.process_batch(
                run.records,
                should_stop=lambda: run.stop_requested,
                on_record=run.on_record,
            )
            if run.stop_requested and run.unprocessed_count > 0:
                run.mark_stopped("Run stopped by user.")
            else:
                run.mark_completed()
        except asyncio.CancelledError:
            run.mark_stopped("Run cancelled during application shutdown.")
            raise
        except Exception:
            logger.warning("Run %s failed unexpectedly", run.run_id)
            run.mark_failed("The run failed unexpectedly.")
        finally:
            if self._active_run_id == run.run_id:
                self._active_run_id = None
            self._active_task = None
            run._task = None

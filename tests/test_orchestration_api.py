"""Focused FastAPI orchestration upload/run/SSE regression tests.

The fixtures use invalid or unsupported rows so these tests never launch a
browser or contact a website.
"""

from __future__ import annotations

import json
import os
import time
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from openpyxl import Workbook

import backend.main as main
from backend.orchestration.contract import (
    ComparisonOutcome,
    FieldComparison,
    OutcomeStatus,
    PostProcessingResult,
    PostProcessingStatus,
    SourceFields,
    VerificationRecord,
    VerificationStatus,
)
from backend.orchestration.orchestrator import OrchestrationConfig, Orchestrator
from backend.orchestration.runs import _public_result
from backend.orchestration.websites import TEXAS_WEBSITE


def _workbook_bytes() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Records"
    sheet.append(
        [
            "Website URL",
            "First Name",
            "Last Name",
            "License Number",
            "License Type",
        ]
    )
    sheet.append(
        [
            "https://txbn.boardsofnursing.org/licenselookup",
            "",
            "",
            "640336",
            "",
        ]
    )
    sheet.append(
        [
            "https://txbn.boardsofnursing.org/licenselookup",
            "   ",
            "  ",
            "",
            "RN",
        ]
    )
    sheet.append(["https://example.com/", "", "", "640336", "RN"])
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _verified_workbook_bytes() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Records"
    sheet.append(
        [
            "Website URL",
            "First Name",
            "Last Name",
            "License Number",
            "License Type",
            "License Status",
        ]
    )
    sheet.append(
        [
            TEXAS_WEBSITE.approved_url,
            "",
            "",
            "640336",
            "RN",
            "Delinquent",
        ]
    )
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _parse_events(text: str) -> list[dict[str, object]]:
    events: list[dict[str, object]] = []
    current: dict[str, object] = {}
    for line in text.splitlines():
        if line.startswith("id: "):
            current["id"] = int(line[4:])
        elif line.startswith("event: "):
            current["event"] = line[7:]
        elif line.startswith("data: "):
            current["data"] = json.loads(line[6:])
        elif line == "" and current:
            events.append(current)
            current = {}
    return events


class OrchestrationApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self._forced = os.environ.pop("FORCE_ENGINE", None)
        self.app = main.create_app()
        self.client = TestClient(self.app)
        self.client.__enter__()

    def tearDown(self) -> None:
        self.client.__exit__(None, None, None)
        if self._forced is not None:
            os.environ["FORCE_ENGINE"] = self._forced

    def _upload(self) -> dict[str, object]:
        response = self.client.post(
            "/api/orchestration/runs",
            files={
                "file": (
                    "records.xlsx",
                    _workbook_bytes(),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
        self.assertEqual(response.status_code, 201)
        return response.json()

    def _stream(self, run_id: str, *, after: int = 0, last_event_id: str | None = None):
        headers = {"Last-Event-ID": last_event_id} if last_event_id is not None else {}
        with self.client.stream(
            "GET",
            f"/api/orchestration/runs/{run_id}/events?after={after}",
            headers=headers,
        ) as response:
            self.assertEqual(response.status_code, 200)
            return _parse_events("".join(response.iter_text()))

    def test_upload_start_stream_and_snapshot(self) -> None:
        run = self._upload()
        self.assertEqual(run["status"], "READY")
        self.assertEqual(run["record_count"], 3)

        start = self.client.post(
            f"/api/orchestration/runs/{run['run_id']}/start"
        )
        self.assertEqual(start.status_code, 202)
        self.assertEqual(start.json()["status"], "RUNNING")

        events = self._stream(str(run["run_id"]))
        self.assertTrue(events)
        self.assertEqual(events[-1]["event"], "batch_completed")
        self.assertEqual(
            [event["id"] for event in events],
            list(range(events[0]["id"], events[-1]["id"] + 1)),
        )

        results = [
            event["data"]["result"]
            for event in events
            if event["event"] == "verification_result"
        ]
        self.assertEqual(
            [result["status"] for result in results],
            [
                "INPUT_VALIDATION_ERROR",
                "INPUT_VALIDATION_ERROR",
                "UNSUPPORTED_WEBSITE",
            ],
        )

        snapshot = self.client.get(
            f"/api/orchestration/runs/{run['run_id']}"
        ).json()
        self.assertEqual(snapshot["status"], "COMPLETED")
        self.assertEqual(snapshot["processed_count"], 3)
        self.assertEqual(snapshot["unprocessed_count"], 0)
        self.assertEqual(len(snapshot["results"]), 3)
        self.assertEqual(
            snapshot["status_counts"],
            {"INPUT_VALIDATION_ERROR": 2, "UNSUPPORTED_WEBSITE": 1},
        )
        snapshot_by_row = {
            result["source_row_number"]: result
            for result in snapshot["results"]
        }
        for streamed in results:
            with self.subTest(row=streamed["source_row_number"]):
                self.assertEqual(
                    streamed,
                    snapshot_by_row[streamed["source_row_number"]],
                )

        # Public results echo the submitted URL and input values for every
        # record-level outcome, including invalid and unsupported rows, without
        # requiring a browser session.
        supported_invalid = snapshot["results"][0]
        self.assertEqual(supported_invalid["status"], "INPUT_VALIDATION_ERROR")
        self.assertEqual(
            supported_invalid["website_url"],
            "https://txbn.boardsofnursing.org/licenselookup",
        )
        self.assertEqual(
            supported_invalid["website_id"], "txbn_boardsofnursing_org"
        )
        self.assertEqual(
            supported_invalid["input_record"]["license_number"], "640336"
        )
        self.assertEqual(
            supported_invalid["input_record"]["license_type"], ""
        )

        self.assertEqual(
            supported_invalid["verification_outcome"], "INPUT_ERROR"
        )
        self.assertFalse(supported_invalid["review_required"])
        self.assertEqual(supported_invalid["search_criteria"], [])
        self.assertEqual(supported_invalid["comparison_scope"], "UNKNOWN")
        self.assertIsNone(supported_invalid["comparison_summary"])
        self.assertEqual(
            supported_invalid["comparison_fields_supplied"], ["license_number"]
        )
        self.assertEqual(
            supported_invalid["findings"][0]["code"], "input_validation_error"
        )
        self.assertEqual(
            supported_invalid["findings"][0]["field"], "license_type"
        )
        evidence = supported_invalid["source_evidence"]
        self.assertEqual(evidence["authority"], "Texas Board of Nursing")
        self.assertEqual(
            evidence["official_url"],
            "https://txbn.boardsofnursing.org/licenselookup",
        )
        self.assertEqual(
            evidence["submitted_url"],
            "https://txbn.boardsofnursing.org/licenselookup",
        )
        self.assertFalse(evidence["visited"])
        self.assertIsNone(evidence["retrieved_at"])
        self.assertIsNotNone(evidence["completed_at"])
        self.assertFalse(evidence["source_fields_available"])
        self.assertFalse(evidence["pdf_available"])
        self.assertNotIn("pdf_path", supported_invalid)

        unsupported = snapshot["results"][2]
        self.assertEqual(unsupported["status"], "UNSUPPORTED_WEBSITE")
        self.assertEqual(unsupported["website_url"], "https://example.com/")
        self.assertEqual(
            unsupported["input_record"]["license_number"], "640336"
        )
        self.assertEqual(
            unsupported["verification_outcome"], "NEEDS_HUMAN_REVIEW"
        )
        self.assertTrue(unsupported["review_required"])
        self.assertEqual(unsupported["search_criteria"], [])
        self.assertEqual(unsupported["comparison_scope"], "UNKNOWN")
        self.assertIsNone(unsupported["comparison_summary"])
        self.assertEqual(
            unsupported["findings"][0]["code"], "unsupported_website"
        )
        unsupported_evidence = unsupported["source_evidence"]
        self.assertEqual(unsupported_evidence["official_url"], "")
        self.assertEqual(unsupported_evidence["authority"], "")
        self.assertEqual(
            unsupported_evidence["submitted_url"], "https://example.com/"
        )
        self.assertFalse(unsupported_evidence["visited"])
        self.assertIsNone(unsupported_evidence["retrieved_at"])

        self.assertEqual(
            snapshot["verification_outcome_counts"],
            {
                "VERIFIED": 0,
                "RECORD_FOUND": 0,
                "DISCREPANCY_FOUND": 0,
                "NEEDS_HUMAN_REVIEW": 1,
                "NO_MATCHING_RECORD": 0,
                "INPUT_ERROR": 2,
            },
        )
        self.assertEqual(snapshot["successful_count"], 0)
        self.assertEqual(snapshot["discrepancy_count"], 0)
        self.assertEqual(snapshot["needs_human_review_count"], 1)

        terminal_summary = events[-1]["data"]["summary"]
        for key in (
            "record_count",
            "processed_count",
            "unprocessed_count",
            "status_counts",
            "review_required_count",
            "input_validation_error_count",
            "pdf_downloaded_count",
            "verification_outcome_counts",
            "successful_count",
            "discrepancy_count",
            "needs_human_review_count",
        ):
            with self.subTest(summary_key=key):
                self.assertEqual(terminal_summary[key], snapshot[key])

        self.assertNotIn("pdf_path", json.dumps(snapshot))
        self.assertNotIn("/Users/", json.dumps(snapshot))

    def test_verified_pdf_result_api_shape_and_summary(self) -> None:
        async def verified_batch(orchestrator, records, *, should_stop=None, on_record=None):
            record = records[0]
            comparisons = (
                FieldComparison("license_number", "640336", "640336", ComparisonOutcome.MATCH),
                FieldComparison("license_type", "RN", "RN", ComparisonOutcome.MATCH),
                FieldComparison(
                    "license_status",
                    "Delinquent",
                    "Delinquent",
                    ComparisonOutcome.MATCH,
                ),
            )
            post_processing = PostProcessingResult(
                status=PostProcessingStatus.COMPLETED,
                message="Post-processing completed.",
                source_fields=SourceFields(
                    license_number="640336",
                    license_type="RN",
                    license_status="Delinquent",
                ),
                comparisons=comparisons,
                review_required=False,
            )
            outcome = orchestrator._outcome(
                record,
                OutcomeStatus.PDF_DOWNLOADED,
                "Synthetic PDF outcome for API contract coverage.",
                website_id=TEXAS_WEBSITE.website_id,
                website_authority=TEXAS_WEBSITE.authority,
                official_url=TEXAS_WEBSITE.approved_url,
                search_criteria=("license_number", "license_type"),
                pdf_path=Path("/tmp/evidence.pdf"),
                post_processing=post_processing,
                verification_status=VerificationStatus.BUSINESS_VERDICT_PENDING,
                source_visited=True,
                source_retrieved_at="2026-12-12T18:23:24Z",
                started=time.perf_counter(),
            )
            on_record(record, outcome)

        response = self.client.post(
            "/api/orchestration/runs",
            files={
                "file": (
                    "verified.xlsx",
                    _verified_workbook_bytes(),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
        self.assertEqual(response.status_code, 201)
        run = response.json()
        with patch(
            "backend.orchestration.runs.Orchestrator.process_batch",
            new=verified_batch,
        ):
            self.client.post(f"/api/orchestration/runs/{run['run_id']}/start")
            events = self._stream(str(run["run_id"]))

        snapshot = self.client.get(
            f"/api/orchestration/runs/{run['run_id']}"
        ).json()
        self.assertEqual(snapshot["status"], "COMPLETED")
        self.assertEqual(snapshot["processed_count"], 1)
        self.assertEqual(snapshot["successful_count"], 1)
        self.assertEqual(snapshot["discrepancy_count"], 0)
        self.assertEqual(snapshot["needs_human_review_count"], 0)
        self.assertEqual(snapshot["pdf_downloaded_count"], 1)
        self.assertEqual(
            snapshot["verification_outcome_counts"],
            {
                "VERIFIED": 1,
                "RECORD_FOUND": 0,
                "DISCREPANCY_FOUND": 0,
                "NEEDS_HUMAN_REVIEW": 0,
                "NO_MATCHING_RECORD": 0,
                "INPUT_ERROR": 0,
            },
        )

        result = snapshot["results"][0]
        self.assertEqual(result["status"], "PDF_DOWNLOADED")
        self.assertEqual(result["verification_outcome"], "VERIFIED")
        self.assertEqual(
            result["verification_status"], "BUSINESS_VERDICT_PENDING"
        )
        self.assertFalse(result["review_required"])
        self.assertEqual(result["comparison_scope"], "COMPARISON")
        self.assertEqual(result["comparison_summary"]["matched"], 3)
        self.assertEqual(result["comparison_summary"]["compared"], 3)
        self.assertEqual(result["findings"], [])
        self.assertEqual(result["pdf_filename"], "evidence.pdf")
        self.assertTrue(result["pdf_available"])
        self.assertTrue(result["source_evidence"]["visited"])
        self.assertEqual(
            result["source_evidence"]["retrieved_at"],
            "2026-12-12T18:23:24Z",
        )
        self.assertEqual(
            result["source_evidence"]["authority"],
            "Texas Board of Nursing",
        )
        self.assertNotIn("pdf_path", json.dumps(snapshot))
        self.assertNotIn("/tmp/", json.dumps(snapshot))

        terminal = events[-1]["data"]["summary"]
        self.assertEqual(terminal["successful_count"], 1)
        self.assertEqual(terminal["pdf_downloaded_count"], 1)
        self.assertEqual(
            terminal["verification_outcome_counts"],
            snapshot["verification_outcome_counts"],
        )

    def test_duplicate_start_lifecycle_and_replay(self) -> None:
        run = self._upload()
        self.client.post(f"/api/orchestration/runs/{run['run_id']}/start")
        self._stream(str(run["run_id"]))

        self.assertEqual(
            self.client.post(
                f"/api/orchestration/runs/{run['run_id']}/start"
            ).status_code,
            409,
        )
        self.assertEqual(
            self.client.post(
                f"/api/orchestration/runs/{run['run_id']}/stop"
            ).status_code,
            409,
        )
        self.assertEqual(
            self.client.get("/api/orchestration/runs/unknown").status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                "/api/orchestration/runs/unknown/events"
            ).status_code,
            404,
        )

        replay = self._stream(str(run["run_id"]), last_event_id="1")
        self.assertTrue(replay)
        self.assertEqual(replay[0]["id"], 2)
        self.assertEqual(replay[-1]["event"], "batch_completed")

        snapshot = self.client.get(
            f"/api/orchestration/runs/{run['run_id']}"
        ).json()
        self.assertEqual(snapshot["processed_count"], 3)
        self.assertEqual(snapshot["successful_count"], 0)
        self.assertEqual(snapshot["discrepancy_count"], 0)
        self.assertEqual(snapshot["needs_human_review_count"], 1)
        self.assertEqual(
            replay[-1]["data"]["summary"]["verification_outcome_counts"],
            snapshot["verification_outcome_counts"],
        )
        self.assertEqual(
            replay[-1]["data"]["summary"]["successful_count"],
            snapshot["successful_count"],
        )
        self.assertEqual(
            replay[-1]["data"]["summary"]["discrepancy_count"],
            snapshot["discrepancy_count"],
        )
        self.assertEqual(
            replay[-1]["data"]["summary"]["needs_human_review_count"],
            snapshot["needs_human_review_count"],
        )

    def test_run_level_failure_summary_parity(self) -> None:
        async def fail_batch(*_args, **_kwargs):
            raise RuntimeError("Synthetic run-level failure.")

        run = self._upload()
        with patch(
            "backend.orchestration.runs.Orchestrator.process_batch",
            new=fail_batch,
        ):
            self.client.post(f"/api/orchestration/runs/{run['run_id']}/start")
            events = self._stream(str(run["run_id"]))

        self.assertEqual(events[-1]["event"], "batch_failed")
        summary = events[-1]["data"]["summary"]
        self.assertEqual(summary["processed_count"], 0)
        self.assertEqual(summary["unprocessed_count"], 3)
        self.assertEqual(summary["successful_count"], 0)
        self.assertEqual(summary["discrepancy_count"], 0)
        self.assertEqual(summary["needs_human_review_count"], 0)
        self.assertEqual(
            summary["verification_outcome_counts"],
            {
                "VERIFIED": 0,
                "RECORD_FOUND": 0,
                "DISCREPANCY_FOUND": 0,
                "NEEDS_HUMAN_REVIEW": 0,
                "NO_MATCHING_RECORD": 0,
                "INPUT_ERROR": 0,
            },
        )

        snapshot = self.client.get(
            f"/api/orchestration/runs/{run['run_id']}"
        ).json()
        self.assertEqual(snapshot["status"], "FAILED")
        for key in (
            "record_count",
            "processed_count",
            "unprocessed_count",
            "status_counts",
            "review_required_count",
            "input_validation_error_count",
            "pdf_downloaded_count",
            "verification_outcome_counts",
            "successful_count",
            "discrepancy_count",
            "needs_human_review_count",
        ):
            with self.subTest(summary_key=key):
                self.assertEqual(summary[key], snapshot[key])

    def test_upload_errors_and_stop_ready(self) -> None:
        self.assertEqual(self.client.post("/api/orchestration/runs").status_code, 422)
        self.assertEqual(
            self.client.post(
                "/api/orchestration/runs",
                files={"file": ("records.txt", b"hello", "text/plain")},
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                "/api/orchestration/runs",
                files={"file": ("records.xlsx", b"not an xlsx", "application/octet-stream")},
            ).status_code,
            400,
        )

        run = self._upload()
        stopped = self.client.post(
            f"/api/orchestration/runs/{run['run_id']}/stop"
        )
        self.assertEqual(stopped.status_code, 202)
        self.assertEqual(stopped.json()["status"], "STOPPED")

        events = self._stream(str(run["run_id"]))
        self.assertEqual(events[-1]["event"], "batch_stopped")
        summary = events[-1]["data"]["summary"]
        self.assertEqual(summary["processed_count"], 0)
        self.assertEqual(summary["unprocessed_count"], 3)
        self.assertEqual(summary["successful_count"], 0)
        self.assertEqual(summary["discrepancy_count"], 0)
        self.assertEqual(summary["needs_human_review_count"], 0)
        self.assertEqual(
            summary["verification_outcome_counts"],
            {
                "VERIFIED": 0,
                "RECORD_FOUND": 0,
                "DISCREPANCY_FOUND": 0,
                "NEEDS_HUMAN_REVIEW": 0,
                "NO_MATCHING_RECORD": 0,
                "INPUT_ERROR": 0,
            },
        )
        stopped_snapshot = self.client.get(
            f"/api/orchestration/runs/{run['run_id']}"
        ).json()
        self.assertEqual(stopped_snapshot["status"], "STOPPED")
        for key in (
            "record_count",
            "processed_count",
            "unprocessed_count",
            "status_counts",
            "review_required_count",
            "input_validation_error_count",
            "pdf_downloaded_count",
            "verification_outcome_counts",
            "successful_count",
            "discrepancy_count",
            "needs_human_review_count",
        ):
            with self.subTest(summary_key=key):
                self.assertEqual(summary[key], stopped_snapshot[key])


class PublicResultSerializationTests(unittest.TestCase):
    """Offline coverage for the enriched public outcome shape."""

    def _make_outcome(self, status: OutcomeStatus):
        record = VerificationRecord(
            source_row_number=7,
            website_url="https://txbn.boardsofnursing.org/licenselookup",
            first_name="Ada",
            last_name="Lovelace",
            license_number="640336",
            license_type="RN",
            full_name="Ada Lovelace",
            license_status="Active",
        )
        orchestrator = Orchestrator(OrchestrationConfig())
        return orchestrator._outcome(
            record,
            status,
            "Synthetic outcome for serialization coverage.",
            website_id="txbn_boardsofnursing_org",
            started=time.perf_counter(),
            pdf_path=(
                Path("/tmp/evidence.pdf")
                if status is OutcomeStatus.PDF_DOWNLOADED
                else None
            ),
        )

    def test_supported_and_pdf_outcomes_include_input_echo(self) -> None:
        for status in (
            OutcomeStatus.INPUT_VALIDATION_ERROR,
            OutcomeStatus.NO_MATCH,
            OutcomeStatus.AMBIGUOUS_RESULT,
            OutcomeStatus.UNSUPPORTED_WEBSITE,
            OutcomeStatus.TECHNICAL_FAILURE,
            OutcomeStatus.REVIEW_REQUIRED,
            OutcomeStatus.PDF_DOWNLOADED,
        ):
            with self.subTest(status=status.value):
                payload = self._make_outcome(status).as_dict()
                self.assertEqual(
                    payload["website_url"],
                    "https://txbn.boardsofnursing.org/licenselookup",
                )
                self.assertEqual(
                    payload["input_record"],
                    {
                        "first_name": "Ada",
                        "last_name": "Lovelace",
                        "full_name": "Ada Lovelace",
                        "name_on_license": "",
                        "license_number": "640336",
                        "license_type": "RN",
                        "license_status": "Active",
                        "original_issue_date": "",
                        "current_issue_date": "",
                        "current_expiration_date": "",
                        "compact_status": "",
                    },
                )
                self.assertEqual(payload["source_row_number"], 7)
                self.assertIn(
                    payload["verification_outcome"],
                    {
                        "VERIFIED",
                        "RECORD_FOUND",
                        "DISCREPANCY_FOUND",
                        "NEEDS_HUMAN_REVIEW",
                        "NO_MATCHING_RECORD",
                        "INPUT_ERROR",
                    },
                )
                self.assertIn("comparison_summary", payload)
                self.assertIsNone(payload["comparison_summary"])
                self.assertIn("comparison_scope", payload)
                self.assertIn("findings", payload)
                self.assertIn("source_evidence", payload)
                self.assertEqual(
                    payload["source_evidence"]["submitted_url"],
                    "https://txbn.boardsofnursing.org/licenselookup",
                )
                self.assertIsNotNone(payload["source_evidence"]["completed_at"])

    def test_public_serializer_removes_pdf_path_and_keeps_artifact_evidence(self) -> None:
        payload = _public_result(
            self._make_outcome(OutcomeStatus.PDF_DOWNLOADED)
        )
        self.assertNotIn("pdf_path", payload)
        self.assertNotIn("/tmp/", json.dumps(payload))
        self.assertEqual(payload["pdf_filename"], "evidence.pdf")
        self.assertTrue(payload["pdf_available"])
        self.assertEqual(
            payload["source_evidence"]["pdf_filename"], "evidence.pdf"
        )
        self.assertTrue(payload["source_evidence"]["pdf_available"])


if __name__ == "__main__":
    unittest.main()

"""Focused FastAPI orchestration upload/run/SSE regression tests.

The fixtures use invalid or unsupported rows so these tests never launch a
browser or contact a website.
"""

from __future__ import annotations

import json
import os
import unittest
from io import BytesIO

from fastapi.testclient import TestClient
from openpyxl import Workbook

import backend.main as main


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
        self.assertEqual(events[-1]["data"]["summary"]["processed_count"], 0)
        self.assertEqual(events[-1]["data"]["summary"]["unprocessed_count"], 3)


if __name__ == "__main__":
    unittest.main()

"""US-01 / AC-01 (S04-C20, S04-R20, S04-X20) backend read API with a fake repository."""
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend-api"))

from fastapi.testclient import TestClient
from app.application import Application

# S04-X20 as the processed SQL row the teammate's repository is expected to return.
X20_ROW = {
    "event_id": "s04-trace-01",
    "device_id": "BIN-01",
    "sensor_field": "fill_level",
    "value": Decimal("90"),
    "unit": "%",
    "status": "accepted",
    "observed_at": datetime(2026, 11, 25, 12, 1, tzinfo=timezone.utc),
    "raw_event": {"run_id": "synthetic-run-01"},  # storage-only column; must not be returned
}
X20_BODY = {
    "event_id": "s04-trace-01",
    "device_id": "BIN-01",
    "sensor_field": "fill_level",
    "value": 90,
    "unit": "%",
    "status": "accepted",
    "observed_at": "2026-11-25T12:01:00Z",
}
BAD_IDS = ("bad%20id", "s04;DROP", "-leading-dash", "x" * 65)


class FakeTelemetryRepository:
    """In-memory stand-in for get_reading and latest_bin_state."""
    def __init__(self, rows=(), error=None):
        self.rows = list(rows)
        self.error = error
        self.calls = []

    def _check(self, call):
        self.calls.append(call)
        if self.error is not None:
            raise self.error

    def get_reading(self, event_id):
        self._check(("get_reading", event_id))
        return next((r for r in self.rows if r["event_id"] == event_id), None)

    def latest_bin_state(self, device_id):
        self._check(("latest_bin_state", device_id))
        rows = [r for r in self.rows if r["device_id"] == device_id]
        return max(rows, key=lambda r: r["observed_at"], default=None)

    def latest(self, filters):
        self._check(("latest", filters))
        return []


class S04ReadApiTests(unittest.TestCase):
    def client(self, repository):
        return TestClient(Application(repository=repository).app)

    def test_event_found_returns_x20_fields_only(self):
        response = self.client(FakeTelemetryRepository([X20_ROW])).get("/api/v1/s04/events/s04-trace-01")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), X20_BODY)

    def test_bin_latest_found_returns_newest_reading(self):
        older = {**X20_ROW, "event_id": "s04-older-01", "value": Decimal("40.5"),
                 "observed_at": datetime(2026, 11, 25, 11, 0, tzinfo=timezone.utc)}
        repository = FakeTelemetryRepository([older, X20_ROW])
        response = self.client(repository).get("/api/v1/s04/bins/BIN-01/latest")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), X20_BODY)
        self.assertEqual(repository.calls, [("latest_bin_state", "BIN-01")])

    def test_non_integral_decimal_stays_numeric(self):
        row = {**X20_ROW, "value": Decimal("65.5"), "unit": "deg C", "sensor_field": "bin_temperature"}
        body = self.client(FakeTelemetryRepository([row])).get("/api/v1/s04/events/s04-trace-01").json()
        self.assertEqual(body["value"], 65.5)

    def test_unknown_event_and_bin_return_404_envelope(self):
        client = self.client(FakeTelemetryRepository([X20_ROW]))
        for path in ("/api/v1/s04/events/s04-missing-99", "/api/v1/s04/bins/BIN-99/latest"):
            with self.subTest(path=path):
                response = client.get(path)
                self.assertEqual(response.status_code, 404)
                self.assertEqual(response.json()["error"]["code"], "not_found")

    def test_bad_id_returns_400_without_repository_call(self):
        repository = FakeTelemetryRepository([X20_ROW])
        client = self.client(repository)
        for bad in BAD_IDS:
            for path in (f"/api/v1/s04/events/{bad}", f"/api/v1/s04/bins/{bad}/latest"):
                with self.subTest(path=path):
                    response = client.get(path)
                    self.assertEqual(response.status_code, 400)
                    self.assertEqual(response.json()["error"]["code"], "invalid_request")
        self.assertEqual(repository.calls, [])

    def test_database_error_returns_safe_503(self):
        secret = "connection to 10.9.8.7 failed: password authentication failed for user postgres"
        client = self.client(FakeTelemetryRepository(error=psycopg.OperationalError(secret)))
        for path in ("/api/v1/s04/events/s04-trace-01", "/api/v1/s04/bins/BIN-01/latest"):
            with self.subTest(path=path):
                response = client.get(path)
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.json()["error"]["code"], "service_unavailable")
                self.assertNotIn("10.9.8.7", response.text)
                self.assertNotIn("password", response.text)

    def test_traces_and_history_accept_s04_filters(self):
        repository = Mock()
        repository.traces.return_value = repository.history.return_value = ([], 0)
        client = self.client(repository)
        upper = "0B0C6F1E-5F5A-4D8E-9A43-2A4C1E8D0F26"
        for sent, passed in (("s04-trace-01", "s04-trace-01"), (upper, upper.lower()), ("A" * 32, "A" * 32)):
            self.assertEqual(client.get("/api/v1/traces", params={"event_id": sent}).status_code, 200)
            self.assertEqual(repository.traces.call_args.args[0]["event_id"], passed)
        for stage in ("raw_inserted", "raw_duplicate", "raw_write_failed"):
            self.assertEqual(client.get("/api/v1/traces", params={"stage": stage}).status_code, 200)
        self.assertEqual(client.get("/api/v1/telemetry", params={"metric": "fill_level"}).status_code, 200)
        repository.reset_mock()
        for path, params in (("traces", {"event_id": "bad id"}), ("traces", {"stage": "nope"}), ("telemetry", {"metric": "nope"})):
            self.assertEqual(client.get("/api/v1/" + path, params=params).status_code, 400)
        self.assertEqual(repository.mock_calls, [])

    def test_lesson11_routes_and_openapi_still_served(self):
        client = self.client(FakeTelemetryRepository())
        self.assertEqual(client.get("/api/v1/telemetry/latest").status_code, 200)
        paths = client.get("/api/openapi.json").json()["paths"]
        for path in ("/api/v1/telemetry", "/api/v1/telemetry/latest", "/api/v1/traces", "/api/v1/health",
                     "/api/v1/s04/events/{event_id}", "/api/v1/s04/bins/{device_id}/latest"):
            self.assertIn(path, paths)
        responses = paths["/api/v1/s04/events/{event_id}"]["get"]["responses"]
        self.assertTrue({"200", "400", "404", "503"} <= responses.keys())
        self.assertNotIn("422", responses)


if __name__ == "__main__":
    unittest.main()

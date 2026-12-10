"""US-06 / AC-16 / F-04 (S04-C26, S04-R26, S04-X26): every S04 endpoint answers a database
outage with a safe 503, and the same event is readable again once the database recovers."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
import sys
import unittest

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend-api"))

from fastapi.testclient import TestClient
from app.application import Application
from app.services.bin_command_service import BinCommandService

# S04-X26: BIN-01 fill_level 90 % observed at 2026-11-25T12:14:00Z, then a database read outage.
OBSERVED_AT = datetime(2026, 11, 25, 12, 14, 0, tzinfo=timezone.utc)
NOW = OBSERVED_AT + timedelta(seconds=30)
X26 = dict(event_id="s04-failure-04", device_id="BIN-01", sensor_field="fill_level", value=Decimal("90"),
           unit="%", status="accepted", observed_at=OBSERVED_AT)
WEIGHT_80 = dict(X26, event_id="s04-weight-04", sensor_field="bin_weight", value=Decimal("80"), unit="kg")
COMMAND_ID = "0b0c6f1e-5f5a-4d8e-9a43-2a4c1e8d0f26"
OPERATOR = {"Authorization": "Bearer s04-demo-operator"}

# Realistic driver text: SQL, a file path, a hostname/IP/port and an authentication failure.
SECRET = ('connection to server at "db-internal.invalid" (10.9.8.7), port 5432 failed: FATAL: password '
          'authentication failed for user "telemetry"\n'
          "SELECT event_id, value FROM s04_readings WHERE event_id = 's04-failure-04'\n"
          '  File "/app/backend-api/app/data/telemetry_repository.py", line 51, in get_reading')
LEAKS = ("SELECT", "s04_readings", "/app/", "telemetry_repository.py", "db-internal.invalid", "10.9.8.7",
         "5432", "password", "FATAL", "OperationalError", "Traceback")
SAFE_503 = {"error": {"code": "service_unavailable", "message": "Telemetry data is temporarily unavailable."}}


class FailingRepository:
    """Fake repository; any method named in `failing` raises psycopg.OperationalError(SECRET)."""
    def __init__(self, *failing):
        self.failing = set(failing)
        self.created = []
        self.commands = {COMMAND_ID: dict(command_id=COMMAND_ID, device_id="BIN-01", command="compact",
                                          state="observed", requested_at=NOW, reported_state="on",
                                          reported_at=NOW + timedelta(seconds=2))}

    def _call(self, name):
        if name in self.failing:
            raise psycopg.OperationalError(SECRET)

    def get_reading(self, event_id):
        self._call("get_reading")
        return X26 if event_id == X26["event_id"] else None

    def latest_bin_state(self, device_id, sensor_field=None):
        self._call("latest_bin_state")
        return WEIGHT_80 if sensor_field == "bin_weight" else X26

    def create_command(self, command):
        self._call("create_command")
        self.created.append(command)

    def get_command(self, command_id):
        self._call("get_command")
        return self.commands.get(command_id)


class FakeTransport:
    run_id, connected = "synthetic-run-01", True

    def __init__(self):
        self.published = []

    def start(self, on_state):
        pass

    def stop(self):
        pass

    def publish(self, payload, timeout):
        self.published.append(payload)
        return True


# (endpoint label, failing repository method, HTTP method, path)
ENDPOINTS = [
    ("event by ID", "get_reading", "GET", "/api/v1/s04/events/s04-failure-04"),
    ("bin latest", "latest_bin_state", "GET", "/api/v1/s04/bins/BIN-01/latest"),
    ("command: reading the safety rule", "latest_bin_state", "POST", "/api/v1/s04/bins/BIN-01/commands"),
    ("command: saving the command", "create_command", "POST", "/api/v1/s04/bins/BIN-01/commands"),
    ("command status", "get_command", "GET", f"/api/v1/s04/bins/BIN-01/commands/{COMMAND_ID}"),
]


class S04DatabaseFailureTests(unittest.TestCase):
    def client(self, repository):
        self.transport = FakeTransport()
        service = BinCommandService(repository, self.transport, utcnow=lambda: NOW)
        return TestClient(Application(repository=repository, bin_command_service=service).app)

    def request(self, client, method, path):
        if method == "POST":
            return client.post(path, json={"command": "compact"}, headers=OPERATOR)
        return client.get(path)

    def test_every_s04_endpoint_returns_safe_503_on_operational_error(self):
        for label, failing, method, path in ENDPOINTS:
            with self.subTest(endpoint=label):
                repository = FailingRepository(failing)
                client = self.client(repository)
                with self.assertLogs(level="ERROR") as logs:
                    response = self.request(client, method, path)
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.json(), SAFE_503)
                self.assertTrue(response.headers["content-type"].startswith("application/json"))
                log_text = "\n".join(logs.output)
                for leak in LEAKS:
                    self.assertNotIn(leak, response.text)
                    if leak != "OperationalError":  # the handler logs only the exception type
                        self.assertNotIn(leak, log_text)
                # A failed database step must not lead to a published or recorded command.
                self.assertEqual(self.transport.published, [])
                if failing != "create_command":
                    self.assertEqual(repository.created, [])

    def test_same_event_is_readable_after_recovery(self):
        repository = FailingRepository(*{f for _, f, _, _ in ENDPOINTS})
        client = self.client(repository)
        with self.assertLogs(level="ERROR"):
            for _, _, method, path in ENDPOINTS[:2] + ENDPOINTS[4:]:
                self.assertEqual(self.request(client, method, path).status_code, 503)
        repository.failing.clear()  # database restored; same application instance, no restart
        expected = dict(event_id="s04-failure-04", device_id="BIN-01", sensor_field="fill_level", value=90,
                        unit="%", status="accepted", observed_at="2026-11-25T12:14:00Z")
        self.assertEqual(client.get("/api/v1/s04/events/s04-failure-04").json(), expected)
        self.assertEqual(client.get("/api/v1/s04/bins/BIN-01/latest").json(), expected)
        self.assertEqual(client.get(f"/api/v1/s04/bins/BIN-01/commands/{COMMAND_ID}").json()["state"], "observed")
        self.assertEqual(self.request(client, "POST", "/api/v1/s04/bins/BIN-01/commands").status_code, 202)


if __name__ == "__main__":
    unittest.main()

"""S04 run-scoped reset: POST /api/v1/s04/runs/{run_id}/reset (operator only), with a fake repository."""
from pathlib import Path
import sys
import unittest

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend-api"))

from fastapi.testclient import TestClient
from app.application import Application
from app.services.bin_command_service import BinCommandService

OPERATOR = {"Authorization": "Bearer s04-demo-operator"}
VIEWER = {"Authorization": "Bearer s04-demo-viewer"}
URL = "/api/v1/s04/runs/{}/reset"


class FakeRepository:
    """Synthetic rows for two runs; reset_run deletes only the requested run's rows."""
    def __init__(self, error=None):
        self.error, self.calls = error, []
        self.rows = {table: [{"run_id": "synthetic-run-01"}] * n + [{"run_id": "synthetic-run-02"}] * 2
                     for table, n in (("raw_telemetry_events", 3), ("telemetry_events", 3), ("actuator_commands", 1))}

    def reset_run(self, run_id):
        self.calls.append(run_id)
        if self.error is not None:
            raise self.error
        deleted = {}
        for table, rows in self.rows.items():
            kept = [row for row in rows if row["run_id"] != run_id]
            deleted[table] = len(rows) - len(kept)
            self.rows[table] = kept
        return deleted


class FakeTransport:
    run_id, connected = "synthetic-run-01", True

    def start(self, on_state):
        pass

    def stop(self):
        pass

    def publish(self, payload, timeout):
        return True


class S04RunResetTests(unittest.TestCase):
    def setUp(self):
        self.repository = FakeRepository()
        self.client = self.make_client(self.repository)

    def make_client(self, repository):
        service = BinCommandService(repository, FakeTransport())
        return TestClient(Application(repository=repository, bin_command_service=service).app)

    def assert_error(self, response, status, code):
        self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(response.json()["error"]["code"], code)

    def test_401_without_valid_credentials(self):
        for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": "Basic s04-demo-operator"}):
            with self.subTest(headers=headers):
                response = self.client.post(URL.format("synthetic-run-01"), headers=headers)
                self.assert_error(response, 401, "unauthenticated")
                self.assertEqual(response.headers["www-authenticate"], "Bearer")
        # Authorisation is decided before run_id validation.
        self.assert_error(self.client.post(URL.format("bad.run")), 401, "unauthenticated")
        self.assertEqual(self.repository.calls, [])

    def test_403_for_viewer(self):
        self.assert_error(self.client.post(URL.format("synthetic-run-01"), headers=VIEWER), 403, "forbidden")
        self.assertEqual(self.repository.calls, [])

    def test_400_for_invalid_run_id(self):
        for run_id in ("x" * 65, "bad.run", "run+1", "r%23", "bad%20id", "r%C3%BCn", "%2A"):
            with self.subTest(run_id=run_id):
                self.assert_error(self.client.post(URL.format(run_id), headers=OPERATOR), 400, "invalid_request")
        self.assertEqual(self.repository.calls, [])

    def test_200_with_deleted_counts_per_table(self):
        response = self.client.post(URL.format("synthetic-run-01"), headers=OPERATOR)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {"run_id": "synthetic-run-01", "deleted": {
            "raw_telemetry_events": 3, "telemetry_events": 3, "actuator_commands": 1}})
        # Resetting again is harmless and reports zero rows.
        again = self.client.post(URL.format("synthetic-run-01"), headers=OPERATOR).json()
        self.assertEqual(again["deleted"], {"raw_telemetry_events": 0, "telemetry_events": 0, "actuator_commands": 0})

    def test_only_requested_run_id_is_passed_to_reset_run(self):
        self.client.post(URL.format("synthetic-run-01"), headers=OPERATOR)
        self.assertEqual(self.repository.calls, ["synthetic-run-01"])
        # The other run's rows are untouched.
        self.assertTrue(all(rows == [{"run_id": "synthetic-run-02"}] * 2 for rows in self.repository.rows.values()))
        # The longest valid ID and both allowed separators reach reset_run unchanged.
        for run_id in ("a" * 64, "Run_02-b"):
            self.client.post(URL.format(run_id), headers=OPERATOR)
        self.assertEqual(self.repository.calls, ["synthetic-run-01", "a" * 64, "Run_02-b"])

    def test_database_error_reaches_safe_503_handler(self):
        repository = FakeRepository(error=psycopg.OperationalError('host "db-internal.invalid" DELETE FROM raw_telemetry_events'))
        with self.assertLogs(level="ERROR"):
            response = self.make_client(repository).post(URL.format("synthetic-run-01"), headers=OPERATOR)
        self.assert_error(response, 503, "service_unavailable")
        for leak in ("db-internal.invalid", "DELETE", "raw_telemetry_events", "OperationalError"):
            self.assertNotIn(leak, response.text)

    def test_openapi_documents_reset(self):
        responses = self.client.get("/api/openapi.json").json()["paths"]["/api/v1/s04/runs/{run_id}/reset"]["post"]["responses"]
        self.assertTrue({"200", "400", "401", "403", "503"} <= responses.keys())


if __name__ == "__main__":
    unittest.main()

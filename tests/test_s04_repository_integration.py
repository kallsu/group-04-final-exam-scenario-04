"""Opt-in S04 backend checks against real PostgreSQL, using database/init.sql in a disposable schema.

These catch what fake repositories cannot. Start a throwaway database and run:

  docker run -d --rm --name s04-test-db -e POSTGRES_PASSWORD=test -p 127.0.0.1:25432:5432 postgres:18.6
  S04_TEST_DATABASE_URL=postgresql://postgres:test@127.0.0.1:25432/postgres \
      python -m unittest tests.test_s04_repository_integration
  docker stop s04-test-db
"""
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend-api"))
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient
from app.application import Application
from app.data.telemetry_repository import TelemetryRepository

URL = os.getenv("S04_TEST_DATABASE_URL")
RUN = "synthetic-run-01"
OPERATOR = {"Authorization": "Bearer s04-demo-operator"}
FIXTURES = {f["id"]: f["payload"] for f in json.loads((ROOT / "fixtures/scenario-cases.yml").read_text("utf-8"))["fixtures"]}


class FakeTransport:
    run_id, connected = RUN, True

    def start(self, on_state):
        self.on_state = on_state

    def stop(self):
        pass

    def publish(self, payload, timeout):
        self.sent = payload
        return True


@unittest.skipUnless(URL, "isolated PostgreSQL opt-in")
class S04RepositoryIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.schema = "s04_integration_" + uuid4().hex
        self.real_connect = psycopg.connect
        with self.real_connect(URL) as conn:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema)))
        self.addCleanup(self.drop_schema)
        with self.connect() as conn:
            conn.execute((ROOT / "database/init.sql").read_text("utf-8"))
        for patcher in (patch.dict(os.environ, {"DATABASE_URL": URL}),
                        patch("app.data.telemetry_repository.psycopg.connect", side_effect=self.connect)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.repository, self.transport = TelemetryRepository(), FakeTransport()
        app = Application(repository=self.repository, bin_command_transport=self.transport)
        app.bin_command_service.start()
        self.client = TestClient(app.app)

    def connect(self, url=URL, **kwargs):
        kwargs["options"] = kwargs.get("options", "") + " -c search_path=" + self.schema
        return self.real_connect(url, **kwargs)

    def drop_schema(self):
        with self.real_connect(URL) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(self.schema)))

    def store(self, payload, received_ago=0, **changes):
        """Insert the typed row that ingestion writes for an accepted S04 reading."""
        raw = {**payload, "run_id": RUN, **changes}
        text = raw["value"] if raw["sensor_field"] == "lid_status" else None
        with self.connect() as conn:
            conn.execute(
                """INSERT INTO telemetry_events (event_id, run_id, device_id, metric, observed_at, received_at,
                       numeric_value, text_value, unit, raw_event)
                   VALUES (%s, %s, %s, %s, %s, now() - make_interval(secs => %s), %s, %s, %s, %s)""",
                (raw["event_id"], RUN, raw["device_id"], raw["sensor_field"], raw["timestamp"], received_ago,
                 None if text else raw["value"], text, raw["unit"], Jsonb(raw)))

    def command(self, command):
        return self.client.post("/api/v1/s04/bins/BIN-01/commands", json={"command": command}, headers=OPERATOR)

    def overview(self, device_id="BIN-01"):
        return self.client.get(f"/api/v1/s04/bins/{device_id}").json()

    def alerts(self):
        return [a["alert_type"] for a in self.client.get("/api/v1/s04/alerts").json()["items"]]

    def test_supplied_fixtures_allow_their_commands(self):
        # AC-02, AC-03, AC-04 and AC-08 exactly as supplied, fixed November timestamps included.
        for fixture, command, alert in (("S04-X01", "compact", "full"), ("S04-X02", "activate alarm", "hot"),
                                        ("S04-X03", "lock deposits", "heavy"), ("S04-X04", "close lid", None)):
            with self.subTest(fixture=fixture):
                self.repository.reset_run(RUN)
                self.store(FIXTURES[fixture])
                response = self.command(command)
                self.assertEqual(response.status_code, 202, response.text)
                stored = self.repository.get_command(response.json()["command_id"])
                self.assertEqual(set(stored["basis_event_ids"]), {FIXTURES[fixture]["event_id"]})
                self.assertEqual(self.alerts(), [alert] if alert else [])

    def test_weight_carried_by_a_fill_reading(self):
        self.store(FIXTURES["S04-X01"])
        weight = self.overview()["readings"]["bin_weight"]
        self.assertEqual((weight["value"], weight["unit"], weight["event_id"]), (80, "kg", "s04-event-01"))
        # A real weight reading from the same moment wins, so a heavy bin is never compacted.
        self.store(FIXTURES["S04-X03"])
        self.assertEqual(self.overview()["readings"]["bin_weight"]["value"], 110)
        self.assertEqual(self.command("compact").json()["error"]["code"], "rule_not_met")
        self.repository.reset_run(RUN)
        for index, bad in enumerate(("80", -1, None, True, {"kg": 80})):
            self.store(FIXTURES["S04-X01"], event_id=f"bad-{index}", weight_kg=bad)
        self.assertIsNone(self.overview()["readings"]["bin_weight"])
        self.assertEqual(self.command("compact").json()["error"]["code"], "no_reading")

    def test_reading_received_too_long_ago_is_stale(self):
        self.store(FIXTURES["S04-X02"], received_ago=61)
        self.assertEqual(self.command("activate alarm").json()["error"]["code"], "stale_reading")

    def test_collection_resets_fill_and_alerts_until_the_next_reading(self):
        self.store(FIXTURES["S04-X01"])
        self.store(FIXTURES["S04-X02"])
        self.assertEqual(self.alerts(), ["full", "hot"])
        url = "/api/v1/s04/bins/BIN-01/collections"
        body = {"collection_id": "COL-01", "source_event_id": "s04-rule-09"}
        response = self.client.post(url, json=body, headers=OPERATOR)
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual((response.json()["fill_before_pct"], response.json()["alerts_cleared"]), (90, ["full", "hot"]))
        overview = self.overview()
        fill = overview["readings"]["fill_level"]
        self.assertEqual((fill["value"], fill["status"], fill["event_id"]), (0, "collected", "s04-rule-09"))
        self.assertEqual((overview["alerts"], overview["last_collection"]["collection_id"]), ([], "COL-01"))
        self.assertEqual(self.command("compact").json()["error"]["code"], "rule_not_met")  # the bin is empty now
        self.assertEqual(self.client.post(url, json=body, headers=OPERATOR).status_code, 409)
        self.assertEqual(len(self.client.get("/api/v1/s04/collections").json()["items"]), 1)
        # The source reading itself is still stored unchanged.
        self.assertEqual(self.client.get("/api/v1/s04/events/s04-event-01").json()["value"], 90)
        self.store(FIXTURES["S04-X20"])
        self.assertEqual(self.overview()["readings"]["fill_level"]["event_id"], "s04-trace-01")
        self.assertEqual(self.alerts(), ["full"])

    def test_lid_open_alert_after_30_seconds(self):
        self.store(FIXTURES["S04-X04"], received_ago=29)
        self.assertEqual(self.alerts(), [])
        self.store(FIXTURES["S04-X04"], event_id="closed", value="closed", received_ago=28, timestamp="2026-11-25T12:00:01Z")
        self.store(FIXTURES["S04-X04"], event_id="open-31", received_ago=27, timestamp="2026-11-25T12:00:02Z", open_duration_s=30)
        self.assertEqual(self.alerts(), ["lid_open"])  # the device's own duration
        self.repository.reset_run(RUN)
        self.store(FIXTURES["S04-X04"], received_ago=31)
        self.store(FIXTURES["S04-X04"], event_id="still-open", timestamp="2026-11-25T12:00:05Z")
        self.assertEqual(self.alerts(), ["lid_open"])  # our own receive times
        self.store(FIXTURES["S04-X04"], event_id="shut", value="closed", timestamp="2026-11-25T12:00:06Z")
        self.assertEqual(self.alerts(), [])

    def test_reported_and_refused_commands(self):
        self.store(FIXTURES["S04-X01"])
        for success, state in ((True, "observed"), (False, "refused")):
            command_id = self.command("compact").json()["command_id"]
            self.transport.on_state("BIN-01", dict(device_id="BIN-01", command_id=command_id, reported_state="on", success=success))
            body = self.client.get(f"/api/v1/s04/bins/BIN-01/commands/{command_id}").json()
            self.assertEqual((body["state"], body["reported_state"]), (state, "on"))
        self.assertEqual(self.overview()["actuators"]["compactor"]["command_id"], command_id)

    def test_both_bins_traces_and_run_scoped_reset(self):
        self.store(FIXTURES["S04-X01"])
        self.store(FIXTURES["S04-X01"], event_id="b2", device_id="BIN-02", value=30)
        items = self.client.get("/api/v1/s04/bins").json()["items"]
        self.assertEqual([(b["bin_id"], b["readings"]["fill_level"]["value"], len(b["alerts"])) for b in items],
                         [("BIN-01", 90, 1), ("BIN-02", 30, 0)])
        with self.connect() as conn:
            conn.execute("INSERT INTO ingestion_trace_events (trace_id, event_id, run_id, stage, outcome) "
                         "VALUES (%s, 's04-event-01', %s, 'raw_inserted', 'succeeded')", (uuid4(), RUN))
        traces = self.client.get("/api/v1/traces?event_id=s04-event-01&stage=raw_inserted").json()
        self.assertEqual((traces["total"], traces["items"][0]["event_id"]), (1, "s04-event-01"))
        self.client.post("/api/v1/s04/bins/BIN-01/collections", json={"collection_id": "COL-01"}, headers=OPERATOR)
        self.command("compact")
        deleted = self.client.post(f"/api/v1/s04/runs/{RUN}/reset", headers=OPERATOR).json()["deleted"]
        self.assertEqual((deleted["telemetry_events"], deleted["collection_records"], deleted["ingestion_trace_events"]), (2, 1, 1))
        self.assertEqual(self.overview()["readings"], dict.fromkeys(("fill_level", "bin_temperature", "bin_weight", "lid_status")))


if __name__ == "__main__":
    unittest.main()

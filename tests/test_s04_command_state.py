"""US-05 / AC-11 (S04-C22, S04-R22, S04-X22): device-reported state for an accepted bin command.

Uses the real S04 MQTT adapter over a fake connection, plus a fake repository.
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import os
from pathlib import Path
import sys
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend-api"))

from fastapi.testclient import TestClient
from app.application import Application
from app.data.bin_command_mqtt import BinCommandMqtt
from app.services.bin_command_service import BinCommandService

NOW = datetime(2026, 11, 25, 12, 1, 0, tzinfo=timezone.utc)
OPERATOR = {"Authorization": "Bearer s04-demo-operator"}
RUN = "synthetic-run-01"
STATE_TOPIC = f"128-354/s04/{RUN}/state/BIN-01"


def reading(event_id, field, value, unit):
    return dict(event_id=event_id, device_id="BIN-01", sensor_field=field, value=value, unit=unit,
                status="accepted", observed_at=NOW - timedelta(seconds=30))


class FakeRepository:
    def __init__(self):
        # BIN-01 at 90 % fill and 80 kg satisfies the compact rule (S04-X01).
        self.readings = {"fill_level": reading("s04-event-01", "fill_level", Decimal("90"), "%"),
                         "bin_weight": reading("s04-weight-01", "bin_weight", Decimal("80"), "kg")}
        self.commands, self.marked, self.error = {}, [], None

    def latest_bin_state(self, device_id, sensor_field=None):
        return self.readings.get(sensor_field) if device_id == "BIN-01" else None

    def create_command(self, command):
        self.commands[command["command_id"]] = dict(command, reported_state=None, reported_at=None)

    def get_command(self, command_id):
        if self.error is not None:
            raise self.error
        return self.commands.get(command_id)

    def mark_command_reported(self, command_id, reported_state, reported_at, refused=False):
        self.marked.append((command_id, reported_state, reported_at))
        command = self.commands[command_id]
        if command["state"] == "pending":  # mirrors UPDATE ... WHERE state = 'pending'
            command.update(state="observed", reported_state=reported_state, reported_at=reported_at,
                           reason_code="device_refused" if refused else None)


class FakeConnection:
    def __init__(self, client_id, on_connect, on_message, *, host, port):
        self.on_connect, self.on_message = on_connect, on_message
        self.connected = Event()
        self.published, self.subscriptions = [], []
        self.client = SimpleNamespace(publish=self.publish, subscribe=self.subscribe)

    def start(self):
        self.connected.set()
        self.on_connect(self.client)

    def stop(self):
        self.connected.clear()

    def publish(self, topic, payload, qos, retain):
        self.published.append((topic, json.loads(payload.decode("utf-8"))))
        return SimpleNamespace(rc=0, wait_for_publish=lambda timeout: None, is_published=lambda: True)

    def subscribe(self, topic, qos):
        self.subscriptions.append((topic, qos))


class CommandStateTests(unittest.TestCase):
    def setUp(self):
        self.now = NOW
        self.repository = FakeRepository()
        with patch.dict(os.environ, {"S04_RUN_ID": RUN}):
            self.mqtt = BinCommandMqtt(FakeConnection)
        self.service = BinCommandService(self.repository, self.mqtt, utcnow=lambda: self.now)
        self.service.start()
        self.client = TestClient(Application(repository=self.repository, bin_command_service=self.service).app)

    def compact(self):
        response = self.client.post("/api/v1/s04/bins/BIN-01/commands", json={"command": "compact"}, headers=OPERATOR)
        self.assertEqual(response.status_code, 202, response.text)
        return response.json()["command_id"]

    def deliver(self, payload, topic=STATE_TOPIC, retain=False):
        raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
        # Call the adapter exactly as Paho's network thread would.
        self.mqtt.connection.on_message(self.mqtt.connection.client,
                                        SimpleNamespace(topic=topic, payload=raw, retain=retain))

    def report(self, command_id, reported_state="on", device_id="BIN-01"):
        # Synthetic S04-X22 report: compactor on, occupied volume 90 % -> 65 %.
        return {"event_id": "s04-state-01", "run_id": RUN, "device_id": device_id, "command_id": command_id,
                "reported_state": reported_state,
                "effect": {"sensor_field": "fill_level", "from": 90, "to": 65, "unit": "%"}}

    def status(self, command_id, device_id="BIN-01"):
        return self.client.get(f"/api/v1/s04/bins/{device_id}/commands/{command_id}")

    def test_matching_report_marks_command_observed(self):
        self.assertEqual(self.mqtt.connection.subscriptions, [(f"128-354/s04/{RUN}/state/+", 1)])
        command_id = self.compact()
        self.assertEqual(self.status(command_id).json(), dict(
            command_id=command_id, command="compact", state="pending", reported_state=None, reported_at=None))
        self.now = NOW + timedelta(seconds=3)
        self.deliver(self.report(command_id))
        self.assertEqual(self.repository.marked, [(command_id, "on", NOW + timedelta(seconds=3))])
        response = self.status(command_id)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), dict(command_id=command_id, command="compact", state="observed",
                                               reported_state="on", reported_at="2026-11-25T12:01:03Z"))

    def test_command_the_bin_refused_is_not_shown_as_observed(self):
        # The simulator still reports "on" from an earlier run when it refuses a command.
        refused, done = self.compact(), self.compact()
        self.deliver({**self.report(refused), "success": False})
        self.deliver({**self.report(done), "success": True})
        body = self.status(refused).json()
        self.assertEqual((body["state"], body["reported_state"]), ("refused", "on"))
        self.assertIsNotNone(body["reported_at"])
        self.assertEqual(self.status(done).json()["state"], "observed")

    def test_wrong_or_already_handled_command_id_is_ignored(self):
        command_id = self.compact()
        self.deliver(self.report(str(uuid4())))  # unknown command ID
        self.deliver(self.report(command_id, device_id="BIN-02"),  # another bin's topic
                     topic=f"128-354/s04/{RUN}/state/BIN-02")
        self.assertEqual(self.repository.marked, [])
        self.deliver(self.report(command_id))
        self.deliver(self.report(command_id, reported_state="off"))  # duplicate after observed
        self.assertEqual(self.repository.marked, [(command_id, "on", NOW)])
        self.assertEqual(self.status(command_id).json()["reported_state"], "on")

    def test_malformed_reports_are_ignored_without_crashing(self):
        command_id = self.compact()
        valid = self.report(command_id)
        for payload in (b"{not json", b"\xff\xfe\x00", b"[]", b'"on"', b"null",
                        {k: v for k, v in valid.items() if k != "command_id"},
                        {**valid, "command_id": "not-a-uuid"}, {**valid, "command_id": 7},
                        {**valid, "device_id": "BIN-02"}, {**valid, "reported_state": 1},
                        {**valid, "reported_state": "ON!!"}, {**valid, "success": "no"}):
            with self.subTest(payload=payload):
                self.deliver(payload)
        self.deliver(valid, retain=True)  # retained replay is not a live report
        self.deliver(valid, topic=f"128-354/s04/{RUN}/command/BIN-01")
        self.deliver(valid, topic=f"128-354/s04/other-run/state/BIN-01")
        self.deliver(valid, topic=STATE_TOPIC + "/extra")
        self.repository.error = RuntimeError("database down")
        with self.assertLogs(level="ERROR"):
            self.deliver(valid)  # a storage outage is logged, not raised into Paho
        self.repository.error = None
        self.assertEqual(self.repository.marked, [])
        self.deliver(valid)  # the subscription still works afterwards
        self.assertEqual(self.status(command_id).json()["state"], "observed")

    def test_no_report_within_10_seconds_times_out(self):
        command_id = self.compact()
        self.now = NOW + timedelta(seconds=9.999)
        self.assertEqual(self.status(command_id).json()["state"], "pending")
        self.now = NOW + timedelta(seconds=10)
        self.assertEqual(self.status(command_id).json(), dict(
            command_id=command_id, command="compact", state="timed_out", reported_state=None, reported_at=None))
        self.now = NOW + timedelta(seconds=11)
        self.deliver(self.report(command_id))  # late report cannot revive a timed-out command
        self.assertEqual(self.repository.marked, [])
        self.assertEqual(self.status(command_id).json()["state"], "timed_out")

    def test_unknown_command_returns_404(self):
        command_id = self.compact()
        for response in (self.status(str(uuid4())), self.status(command_id, device_id="BIN-02")):
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.json()["error"]["code"], "not_found")
        self.assertEqual(self.status("not-a-uuid").status_code, 400)
        paths = self.client.get("/api/openapi.json").json()["paths"]
        self.assertIn("404", paths["/api/v1/s04/bins/{device_id}/commands/{command_id}"]["get"]["responses"])


if __name__ == "__main__":
    unittest.main()

"""US-02 authorised bin commands (S04-C01..C04, S04-C22 / S04-X22) with fake repository and transport."""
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
from uuid import UUID

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend-api"))

from fastapi.testclient import TestClient
from app.application import Application
from app.data.bin_command_mqtt import BinCommandMqtt
from app.services.bin_command_service import BinCommandService

NOW = datetime(2026, 11, 25, 12, 1, 0, tzinfo=timezone.utc)
OPERATOR = {"Authorization": "Bearer s04-demo-operator"}
VIEWER = {"Authorization": "Bearer s04-demo-viewer"}
URL = "/api/v1/s04/bins/BIN-01/commands"


def reading(event_id, field, value, unit, age_s=30):
    return dict(event_id=event_id, device_id="BIN-01", sensor_field=field, value=value, unit=unit,
                status="accepted", observed_at=NOW - timedelta(seconds=age_s))


# Synthetic BIN-01 readings shaped after S04-X01..X04 (weight 80 kg comes from S04-X01).
FILL_90 = reading("s04-event-01", "fill_level", Decimal("90"), "%")
WEIGHT_80 = reading("s04-weight-01", "bin_weight", Decimal("80"), "kg")


class FakeRepository:
    def __init__(self, readings=(), log=None, error=None):
        self.readings = {r["sensor_field"]: r for r in readings}
        self.commands, self.log, self.error = [], log if log is not None else [], error

    def latest_bin_state(self, device_id, sensor_field=None):
        if self.error is not None:
            raise self.error
        row = self.readings.get(sensor_field)
        return row if row is not None and row["device_id"] == device_id else None

    def create_command(self, command):
        self.log.append("create_command")
        self.commands.append(dict(command))


class FakeTransport:
    run_id = "synthetic-run-01"

    def __init__(self, log=None, result=True):
        self.connected, self.result = True, result
        self.published, self.log = [], log if log is not None else []

    def start(self, on_state):
        pass

    def stop(self):
        pass

    def publish(self, payload, timeout):
        self.log.append("publish")
        self.published.append(payload)
        return self.result


class BinCommandApiTests(unittest.TestCase):
    def client(self, *readings, error=None, publish_result=True):
        log = []
        self.repository = FakeRepository(readings, log, error)
        self.transport = FakeTransport(log, publish_result)
        self.log = log
        service = BinCommandService(self.repository, self.transport, utcnow=lambda: NOW)
        return TestClient(Application(repository=self.repository, bin_command_service=service).app)

    def assert_no_effect(self):
        self.assertEqual(self.repository.commands, [])
        self.assertEqual(self.transport.published, [])

    def assert_error(self, response, status, code):
        self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(response.json()["error"]["code"], code)

    def test_401_missing_or_invalid_credential(self):
        client = self.client(FILL_90, WEIGHT_80)
        for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": "Basic s04-demo-operator"},
                        {"Authorization": "s04-demo-operator"},
                        [("Authorization", "Bearer s04-demo-operator"), ("Authorization", "Bearer s04-demo-operator")]):
            with self.subTest(headers=headers):
                response = client.post(URL, json={"command": "compact"}, headers=headers)
                self.assert_error(response, 401, "unauthenticated")
                self.assertEqual(response.headers["www-authenticate"], "Bearer")
        # Authorisation is decided before path or body validation.
        self.assert_error(client.post("/api/v1/s04/bins/bad%20id/commands", json={"command": "explode"}),
                          401, "unauthenticated")
        self.assert_no_effect()

    def test_403_viewer_and_body_role_cannot_escalate(self):
        client = self.client(FILL_90, WEIGHT_80)
        self.assert_error(client.post(URL, json={"command": "compact"}, headers=VIEWER), 403, "forbidden")
        self.assert_error(client.post(URL, json={"command": "compact", "role": "operator"}, headers=VIEWER),
                          403, "forbidden")
        self.assert_no_effect()

    def test_400_unknown_command_or_body(self):
        client = self.client(FILL_90, WEIGHT_80)
        for body in ({"command": "explode"}, {"command": "Compact"}, {"command": "activate_alarm"},
                     {"command": "compact", "role": "operator"}, {}, ["compact"], "compact"):
            with self.subTest(body=body):
                self.assert_error(client.post(URL, json=body, headers=OPERATOR), 400, "invalid_request")
        self.assert_error(client.post("/api/v1/s04/bins/bad%20id/commands", json={"command": "compact"},
                                      headers=OPERATOR), 400, "invalid_request")
        self.assert_no_effect()

    def test_409_rule_not_met_stale_or_missing(self):
        cases = [
            ("compact", [reading("f", "fill_level", 84, "%"), WEIGHT_80], "rule_not_met"),
            ("compact", [FILL_90, reading("w", "bin_weight", 100, "kg")], "rule_not_met"),
            ("compact", [FILL_90], "no_reading"),
            ("compact", [reading("f", "fill_level", 90, "%", age_s=61), WEIGHT_80], "stale_reading"),
            ("compact", [reading("f", "fill_level", 90, "%", age_s=-30), WEIGHT_80], "stale_reading"),
            ("compact", [reading("f", "fill_level", 0.9, "ratio"), WEIGHT_80], "rule_not_met"),
            ("activate alarm", [reading("t", "bin_temperature", 60, "deg C")], "rule_not_met"),
            ("lock deposits", [reading("w", "bin_weight", Decimal("99.9"), "kg")], "rule_not_met"),
            ("lock deposits", [reading("w", "bin_weight", "110", "kg")], "rule_not_met"),
            ("close lid", [reading("l", "lid_status", "closed", "enum")], "rule_not_met"),
        ]
        for command, readings, code in cases:
            with self.subTest(command=command, readings=readings):
                client = self.client(*readings)
                self.assert_error(client.post(URL, json={"command": command}, headers=OPERATOR), 409, code)
                self.assert_no_effect()

    def test_freshness_counts_from_receipt_not_the_fixture_timestamp(self):
        old = NOW - timedelta(days=18)
        def stored(row, age_s):
            return dict(row, observed_at=old, received_at=NOW - timedelta(seconds=age_s))
        client = self.client(stored(FILL_90, 60), stored(WEIGHT_80, 5))
        self.assertEqual(client.post(URL, json={"command": "compact"}, headers=OPERATOR).status_code, 202)
        client = self.client(stored(FILL_90, 61), stored(WEIGHT_80, 5))
        self.assert_error(client.post(URL, json={"command": "compact"}, headers=OPERATOR), 409, "stale_reading")
        # A reading claiming to come from the future is refused however recently it arrived.
        future = dict(FILL_90, observed_at=NOW + timedelta(seconds=30), received_at=NOW)
        client = self.client(future, stored(WEIGHT_80, 5))
        self.assert_error(client.post(URL, json={"command": "compact"}, headers=OPERATOR), 409, "stale_reading")

    def test_202_x22_compact_records_then_publishes_payload(self):
        client = self.client(FILL_90, WEIGHT_80)
        response = client.post(URL, json={"command": "compact"}, headers=OPERATOR)
        self.assertEqual(response.status_code, 202, response.text)
        body = response.json()
        self.assertEqual(set(body), {"command_id", "state"})
        self.assertEqual(body["state"], "pending")
        command_id = str(UUID(body["command_id"]))
        self.assertEqual(self.transport.published, [{"event_id": command_id, "run_id": "synthetic-run-01",
                                                     "device_id": "BIN-01", "command": "compact"}])
        self.assertEqual(self.repository.commands, [dict(
            command_id=command_id, run_id="synthetic-run-01", device_id="BIN-01", command="compact",
            state="pending", requested_role="operator", requested_at=NOW,
            basis_event_ids=["s04-event-01", "s04-weight-01"])])
        self.assertEqual(self.log, ["create_command", "publish"])

    def test_202_each_command_at_its_boundary(self):
        cases = [
            ("compact", [reading("f", "fill_level", 85, "%"), reading("w", "bin_weight", 99.9, "kg")]),
            ("activate alarm", [reading("t", "bin_temperature", Decimal("60.1"), "deg C")]),
            ("lock deposits", [reading("w", "bin_weight", 100, "kg")]),
            ("close lid", [reading("l", "lid_status", "open", "enum", age_s=60)]),
        ]
        for command, readings in cases:
            with self.subTest(command=command):
                client = self.client(*readings)
                self.assertEqual(client.post(URL, json={"command": command}, headers=OPERATOR).status_code, 202)
                self.assertEqual(self.transport.published[0]["command"], command)

    def test_503_publication_failed_and_database_error(self):
        client = self.client(FILL_90, WEIGHT_80, publish_result=False)
        self.assert_error(client.post(URL, json={"command": "compact"}, headers=OPERATOR), 503, "publication_failed")
        self.assertEqual(len(self.repository.commands), 1)
        client = self.client(error=psycopg.OperationalError("host 10.9.8.7 password failed"))
        response = client.post(URL, json={"command": "compact"}, headers=OPERATOR)
        self.assert_error(response, 503, "service_unavailable")
        self.assertNotIn("10.9.8.7", response.text)
        self.assert_no_effect()

    def test_openapi_documents_command_route(self):
        paths = self.client().get("/api/openapi.json").json()["paths"]
        responses = paths["/api/v1/s04/bins/{device_id}/commands"]["post"]["responses"]
        self.assertTrue({"202", "400", "401", "403", "409", "503"} <= responses.keys())
        self.assertIn("/api/v1/actuators/{device_id}/commands", paths)


class FakeConnection:
    def __init__(self, client_id, *callbacks, host, port):
        self.client_id, self.host, self.port = client_id, host, port
        self.connected = Event()
        self.connected.set()
        self.calls = []
        self.client = SimpleNamespace(publish=self.publish)

    def publish(self, topic, payload, qos, retain):
        self.calls.append((topic, payload, qos, retain))
        return SimpleNamespace(rc=0, wait_for_publish=lambda timeout: None, is_published=lambda: True)


class BinCommandMqttTests(unittest.TestCase):
    def test_defaults_target_local_broker(self):
        with patch.dict(os.environ, {}, clear=False):
            for name in ("S04_MQTT_HOST", "S04_MQTT_PORT", "S04_RUN_ID"):
                os.environ.pop(name, None)
            mqtt = BinCommandMqtt(FakeConnection)
        connection = mqtt.connection
        self.assertEqual((connection.client_id, connection.host, connection.port),
                         ("s04-synthetic-run-01-backend", "public-broker", 1883))

    def test_assessed_settings_topic_qos_and_json(self):
        env = {"S04_MQTT_HOST": "test.mosquitto.org", "S04_MQTT_PORT": "1883", "S04_RUN_ID": "r7Kq2"}
        with patch.dict(os.environ, env):
            mqtt = BinCommandMqtt(FakeConnection)
        payload = {"event_id": "c1", "run_id": "r7Kq2", "device_id": "BIN-01", "command": "close lid"}
        self.assertTrue(mqtt.publish(payload, timeout=2))
        topic, raw, qos, retain = mqtt.connection.calls[0]
        self.assertEqual((mqtt.connection.client_id, mqtt.connection.host), ("s04-r7Kq2-backend", "test.mosquitto.org"))
        self.assertEqual((topic, qos, retain), ("128-354/s04/r7Kq2/command/BIN-01", 1, False))
        self.assertEqual(json.loads(raw.decode("utf-8")), payload)

    def test_rejects_wildcard_run_or_device_and_disconnected(self):
        with patch.dict(os.environ, {"S04_RUN_ID": "run/#"}):
            with self.assertRaises(ValueError):
                BinCommandMqtt(FakeConnection)
        with patch.dict(os.environ, {"S04_RUN_ID": "r1"}):
            mqtt = BinCommandMqtt(FakeConnection)
        self.assertFalse(mqtt.publish({"device_id": "BIN-+"}, timeout=2))
        mqtt.connection.connected.clear()
        self.assertFalse(mqtt.publish({"device_id": "BIN-01"}, timeout=2))
        self.assertEqual(mqtt.connection.calls, [])


if __name__ == "__main__":
    unittest.main()

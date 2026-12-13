"""US-06 / AC-15 / F-03. Reject invalid fill levels and prove recovery.

The same isolated stack also checks AC-09 lid telemetry (see compose.f03.yml).
The ordinary unit suite checks the fixture and the rules for interpreting evidence.
"""
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from queue import Queue
import re
import time
import unittest
from urllib.error import HTTPError
from urllib.request import urlopen
from uuid import uuid4

import paho.mqtt.client as mqtt
import psycopg


FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "scenario-cases.yml"


def inputs(run_id):
    data = json.loads(FIXTURES.read_text(encoding="utf-8"))
    fixtures = {row["id"]: row["payload"] for row in data["fixtures"] if "payload" in row}
    # Keep the X25 event ID. A fresh control ID avoids reusing an earlier success.
    invalid = dict(fixtures["S04-X25"], run_id=run_id)
    control = dict(fixtures["S04-X20"], run_id=run_id, event_id=str(uuid4()))
    return invalid, control


def numeric_rejection(reason):
    """An unrelated parse error or an offline consumer cannot pass F-03."""
    text = (reason or "").lower()
    return bool(re.search(r"\bfill_level\b", text) and
                re.search(r"\b(?:numeric|number|finite|integer|float)\b", text))


def missing_reading(status, body):
    # A missing FastAPI route also returns HTTP 404. Check the public error shape.
    return (status == 404 and isinstance(body, dict) and set(body) == {"error"}
            and body["error"] == {"code": "not_found", "message": "No reading has this event ID."})


class F03FixtureTests(unittest.TestCase):
    def test_bad_and_good_readings_have_the_same_sensor_and_scope(self):
        run = uuid4().hex
        bad, good = inputs(run)
        self.assertEqual((bad["event_id"], bad["value"]), ("s04-failure-03", "invalid"))
        self.assertNotEqual(bad["event_id"], good["event_id"])
        self.assertEqual(good["value"], 90)
        for reading in (bad, good):
            self.assertEqual((reading["device_id"], reading["sensor_field"], reading["unit"],
                              reading["run_id"]), ("BIN-01", "fill_level", "%", run))

    def test_requires_a_specific_numeric_rejection(self):
        self.assertTrue(numeric_rejection("fill_level must be a finite number"))
        for reason in (None, "Expected a telemetry envelope", "Unknown metric",
                       "event_id must be a UUID", "fill_level absent", "temperature must be numeric"):
            with self.subTest(reason=reason):
                self.assertFalse(numeric_rejection(reason))

    def test_missing_route_is_not_proof_of_rejection(self):
        missing = {"error": {"code": "not_found", "message": "No reading has this event ID."}}
        self.assertFalse(missing_reading(404, {"detail": "Not Found"}))
        self.assertFalse(missing_reading(503, missing))
        self.assertFalse(missing_reading(404, {**missing, "traceback": "internal details"}))
        self.assertTrue(missing_reading(404, missing))


@unittest.skipUnless(os.getenv("S04_F03_LIVE") == "1", "requires isolated F-03 stack")
class S04LiveTests(unittest.TestCase):
    def setUp(self):
        self.run_id = os.environ["S04_RUN_ID"]
        self.assertRegex(self.run_id, r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
        self.topic = f"128-354/s04/{self.run_id}/telemetry/BIN-01"
        self.db = psycopg.connect(os.environ["DATABASE_URL"], autocommit=True,
                                  connect_timeout=5, options="-c default_transaction_read_only=on")
        self.addCleanup(self.db.close)
        self.start_id = self.db.execute("SELECT coalesce(max(trace_event_id), 0) FROM ingestion_trace_events").fetchone()[0]
        self.inbox = Queue()
        subscribed = Queue()
        observer = self.client("observer")
        observer.on_message = lambda client, data, msg: self.inbox.put(msg)
        observer.on_subscribe = lambda client, data, mid, codes, props: subscribed.put(codes)
        self.assertEqual(observer.subscribe(self.topic, qos=1)[0], mqtt.MQTT_ERR_SUCCESS)
        self.assertEqual(subscribed.get(timeout=5), [1])

    def client(self, role):
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"s04-{self.run_id}-{role}")
        connected = Queue()
        client.on_connect = lambda c, d, f, reason, props: connected.put(reason)
        client.connect("public-broker", 1883)
        client.loop_start()
        self.addCleanup(client.loop_stop)
        self.addCleanup(client.disconnect)
        self.assertEqual(connected.get(timeout=5), 0)
        return client

    def send_and_observe(self, sender, payload):
        ack = sender.publish(self.topic, json.dumps(payload), qos=1, retain=False)
        ack.wait_for_publish(timeout=5)
        self.assertTrue(ack.is_published())
        msg = self.inbox.get(timeout=5)
        self.assertEqual((msg.topic, msg.qos, msg.retain), (self.topic, 1, False))
        self.assertEqual(json.loads(msg.payload), payload)
        print("Observed", datetime.now(timezone.utc).isoformat(), msg.topic, msg.payload.decode())

    def counts(self, event_id):
        # Check globally by ID, including accidental writes under a different run.
        raw = self.db.execute("SELECT count(*) FROM raw_telemetry_events WHERE event_id = %s",
                              (event_id,)).fetchone()[0]
        typed = self.db.execute("SELECT count(*) FROM telemetry_events WHERE event_id = %s",
                                (event_id,)).fetchone()[0]
        return raw, typed

    def rejection(self, event_id):
        row = self.db.execute("""
            SELECT error_message FROM ingestion_trace_events
            WHERE trace_event_id > %s AND event_id = %s AND device_id = 'BIN-01'
              AND run_id = %s
              AND stage = 'message_rejected' AND outcome = 'rejected'
            ORDER BY trace_event_id DESC LIMIT 1
        """, (self.start_id, event_id, self.run_id)).fetchone()
        return row[0] if row else None

    def get(self, path):
        try:
            response = urlopen("http://backend:8000/api/v1/" + path, timeout=4)
        except HTTPError as exc:
            response = exc
        with response:
            try:
                body = json.load(response)
            except (ValueError, UnicodeError):
                # Record the status, but never expose an internal server error body.
                body = {}
            return response.status, body

    def health(self):
        status, body = self.get("health")
        self.assertEqual((status, body["status"], body["database"]), (200, "ok", "ok"))
        print("API and database healthy", body.get("checked_at"))

    def test_invalid_fill_then_valid_reading(self):
        bad, good = inputs(self.run_id)
        bad_id, good_id = bad["event_id"], good["event_id"]
        self.health()
        for event_id in (bad_id, good_id):
            before = self.counts(event_id)
            print("Before", event_id, "raw/typed", before)
            self.assertEqual(before, (0, 0), "Use a fresh isolated database")

        sender = self.client("sender")
        self.send_and_observe(sender, bad)
        deadline = time.monotonic() + 5
        while not self.rejection(bad_id) and time.monotonic() < deadline:
            time.sleep(0.1)
        after_bad = self.counts(bad_id)
        missing = self.get("s04/events/" + bad_id)

        # Require the same path to process a good BIN-01 reading after the failure.
        self.send_and_observe(sender, good)
        self.wait_for_storage(good_id)
        reason = self.rejection(bad_id)
        final_bad, final_good = self.counts(bad_id), self.counts(good_id)
        status, body = self.get("s04/events/" + good_id)
        final_missing = self.get("s04/events/" + bad_id)
        print("Invalid raw/typed", after_bad, "reason", reason, "HTTP", missing[0],
              "structured not_found", missing_reading(*missing))
        print("After control raw/typed", final_bad, final_good, "control HTTP", status,
              "invalid HTTP", final_missing[0], "structured not_found", missing_reading(*final_missing))
        self.health()
        with self.subTest(check="rejected by ingestion for the correct reason"):
            self.assertTrue(numeric_rejection(reason), "Missing numeric fill_level rejection for this run")
        with self.subTest(check="invalid reading never stored"):
            self.assertEqual(after_bad, (0, 0))
            self.assertEqual(final_bad, (0, 0))
        with self.subTest(check="structured not_found before and after recovery"):
            self.assertTrue(missing_reading(*missing))
            self.assertTrue(missing_reading(*final_missing))
        with self.subTest(check="valid reading persisted and readable"):
            self.assertEqual(final_good, (1, 1))
            self.assert_reading(good, status, body)
            print("Recovery", json.dumps(body))

    def wait_for_storage(self, event_id):
        deadline = time.monotonic() + 5
        while self.counts(event_id) != (1, 1) and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertEqual(self.counts(event_id), (1, 1), event_id)

    def assert_reading(self, event, status, body):
        stored = self.db.execute("""
            SELECT r.raw_event, t.metric, t.numeric_value, t.text_value, t.unit, t.status
            FROM raw_telemetry_events r JOIN telemetry_events t USING (event_id, run_id, device_id)
            WHERE r.event_id = %s AND r.run_id = %s AND r.device_id = 'BIN-01'
        """, (event["event_id"], self.run_id)).fetchone()
        value = event["value"]
        typed = (None, value) if isinstance(value, str) else (value, None)
        self.assertEqual(stored, (event, event["sensor_field"], *typed, event["unit"], "accepted"))
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "accepted")
        for key in ("event_id", "device_id", "sensor_field", "value", "unit"):
            self.assertEqual(body[key], event[key])

    def test_lid_timer_delivery(self):
        from gateway.bin_mqtt import BinMQTT
        from tools.bin_simulator import load_fixture

        simulator = BinMQTT(self.run_id)
        simulator.connection.host = "public-broker"
        simulator.start()
        self.addCleanup(simulator.stop)
        self.assertTrue(simulator.connection.connected.wait(timeout=5))
        bin_01 = simulator.bins["BIN-01"]
        bin_01.open_lid()
        opened = bin_01.lid_opened_at
        samples = []
        for second, expected in ((29, "open"), (30, "closed")):
            time.sleep(max(0, opened + second - time.monotonic()))
            elapsed = time.monotonic() - opened
            self.assertEqual(int(elapsed), second, "Timer check missed its sampling window")
            simulator.check_lid_timers()
            samples.append((round(elapsed, 4), self.observe_lid(simulator, expected)))

        # X08 loads a lid already open for 30 s. The next poll should close it.
        load_fixture(simulator, "S04-X08")
        self.assertEqual(bin_01.lid_status, "open")
        self.assertGreaterEqual(bin_01.lid_open_duration(), 30)
        simulator.check_lid_timers()
        samples.append(("S04-X08", self.observe_lid(simulator, "closed")))

        # Keep storage and HTTP waits out of the 29-to-30-second interval.
        self.assertEqual(len({event["event_id"] for _, event in samples}), 3)
        for sample, event in samples:
            self.wait_for_storage(event["event_id"])
            status, body = self.get("s04/events/" + event["event_id"])
            self.assert_reading(event, status, body)
            print("Lid verified", sample, json.dumps(body))

    def observe_lid(self, simulator, expected):
        self.assertEqual(simulator.bins["BIN-01"].get_status()["lid_status"], expected)
        events = simulator.publish_telemetry("BIN-01")
        for event in events:
            msg = self.inbox.get(timeout=5)
            self.assertEqual((msg.topic, msg.qos, msg.retain), (self.topic, 1, False))
            self.assertEqual(json.loads(msg.payload), event)
        lid, = (event for event in events if event["sensor_field"] == "lid_status")
        self.assertEqual((lid["value"], lid["open_duration_s"]), (expected, 29 if expected == "open" else 0))
        return lid


if __name__ == "__main__":
    unittest.main()

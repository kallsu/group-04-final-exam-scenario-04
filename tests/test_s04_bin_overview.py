"""S04 bin overview, alerts and collections (US-01, US-04, AC-05..AC-07, AC-10) with a fake repository."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
import sys
import unittest

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend-api"))

from fastapi.testclient import TestClient
from app.application import Application

T0 = datetime(2026, 11, 25, 12, 0, tzinfo=timezone.utc)
OPERATOR = {"Authorization": "Bearer s04-demo-operator"}
VIEWER = {"Authorization": "Bearer s04-demo-viewer"}
COLLECT = "/api/v1/s04/bins/BIN-01/collections"
UNITS = {"fill_level": "%", "bin_temperature": "deg C", "bin_weight": "kg", "lid_status": "enum"}


def status(bin_id="BIN-01", lid_open_s=None, collected=None, **values):
    readings = dict.fromkeys(UNITS)
    for field, value in values.items():
        readings[field] = dict(event_id=f"s04-{field}", device_id=bin_id, sensor_field=field, value=value,
                               unit=UNITS[field], status="accepted", observed_at=T0, received_at=T0)
    last = None if collected is None else dict(collection_id="COL-01", bin_id=bin_id, collected_at=collected,
        fill_before_pct=Decimal(90), fill_after_pct=Decimal(0), source_event_id="s04-rule-09")
    return dict(bin_id=bin_id, readings=readings, lid_open_s=lid_open_s, actuators={}, last_collection=last,
                thresholds=dict(bin_id=bin_id, fill_trigger_pct=Decimal(85), temp_trigger_c=Decimal(60),
                                safe_weight_kg=Decimal(100), lid_close_after_s=30))


class FakeRepository:
    def __init__(self, *statuses, error=None):
        self.statuses, self.error, self.recorded = list(statuses), error, []

    def bin_statuses(self, bin_id=None):
        if self.error:
            raise self.error
        return [s for s in self.statuses if bin_id in (None, s["bin_id"])]

    def bin_status(self, bin_id):
        return next(iter(self.bin_statuses(bin_id)), None)

    def collections(self, bin_id, limit):
        if self.error:
            raise self.error
        self.filters = (bin_id, limit)
        return [c["collection"] for c in self.recorded]

    def record_collection(self, collection_id, bin_id, **fields):
        if any(c["collection"]["collection_id"] == collection_id for c in self.recorded):
            return dict(inserted=False, collection=None, alerts_cleared=0)
        self.run_id = fields.pop("run_id")
        row = dict(collection_id=collection_id, bin_id=bin_id, collected_at=T0, **fields)
        self.recorded.append(dict(collection=row))
        return dict(inserted=True, collection=row, alerts_cleared=0)


class BinOverviewTests(unittest.TestCase):
    def client(self, *statuses, error=None):
        self.repository = FakeRepository(*statuses, error=error)
        return TestClient(Application(repository=self.repository).app)

    def alert_types(self, **values):
        return [a["alert_type"] for a in self.client(status(**values)).get("/api/v1/s04/alerts").json()["items"]]

    def test_overview_shows_every_bin_with_source_event_ids(self):
        bin1 = status(fill_level=Decimal(90), bin_weight=Decimal("80.5"), lid_status="closed")
        bin1["actuators"] = {"compactor": dict(actuator_type="compactor", reported_state="on", command_id="c1", reported_at=T0)}
        client = self.client(bin1, status("BIN-02", fill_level=Decimal(30)))
        items = client.get("/api/v1/s04/bins").json()["items"]
        self.assertEqual([(b["bin_id"], b["readings"]["fill_level"]["value"]) for b in items], [("BIN-01", 90), ("BIN-02", 30)])
        one = client.get("/api/v1/s04/bins/BIN-01").json()
        self.assertEqual(one, items[0])
        self.assertEqual(one["readings"]["fill_level"], dict(event_id="s04-fill_level", sensor_field="fill_level", value=90,
            unit="%", status="accepted", observed_at="2026-11-25T12:00:00Z", received_at="2026-11-25T12:00:00Z"))
        self.assertEqual(one["readings"]["bin_weight"]["value"], 80.5)
        self.assertIsNone(one["readings"]["bin_temperature"])  # absent sensors are not invented
        self.assertEqual(one["actuators"]["compactor"]["reported_state"], "on")
        self.assertIsNone(one["actuators"]["bin_lock"])
        self.assertEqual([a["alert_type"] for a in one["alerts"]], ["full"])
        self.assertEqual(one["alerts"][0]["source_event_id"], "s04-fill_level")
        self.assertEqual(client.get("/api/v1/s04/bins/BIN-99").status_code, 404)
        self.assertEqual(client.get("/api/v1/s04/bins/bad%20id").status_code, 400)

    def test_alerts_at_each_threshold(self):
        cases = [(dict(fill_level=84.9), []), (dict(fill_level=85), ["full"]),
                 (dict(bin_temperature=60), []), (dict(bin_temperature=Decimal("60.1")), ["hot"]),
                 (dict(bin_weight=99.9), []), (dict(bin_weight=100), ["heavy"]),
                 (dict(lid_status="open", lid_open_s=29.9), []), (dict(lid_status="open", lid_open_s=30), ["lid_open"]),
                 (dict(lid_status="closed"), []), ({}, [])]
        for values, expected in cases:
            with self.subTest(values=values):
                self.assertEqual(self.alert_types(**values), expected)

    def test_collection_clears_alerts_until_a_later_reading(self):
        full = dict(fill_level=90, bin_temperature=65)
        self.assertEqual(self.alert_types(collected=T0, **full), [])
        self.assertEqual(self.alert_types(collected=T0 - timedelta(seconds=1), **full), ["full", "hot"])

    def test_operator_records_a_collection(self):
        client = self.client(status(fill_level=Decimal(90)))
        response = client.post(COLLECT, json={"collection_id": "COL-01", "source_event_id": "s04-rule-09"}, headers=OPERATOR)
        self.assertEqual(response.status_code, 201, response.text)
        expected = dict(collection_id="COL-01", bin_id="BIN-01", collected_at="2026-11-25T12:00:00Z",
                        fill_before_pct=90, fill_after_pct=0, source_event_id="s04-rule-09")
        self.assertEqual(response.json(), dict(expected, alerts_cleared=["full"]))
        self.assertEqual(self.repository.run_id, "synthetic-run-01")
        self.assertEqual(client.get("/api/v1/s04/collections?device_id=BIN-01&limit=5").json(), {"items": [expected]})
        self.assertEqual(self.repository.filters, ("BIN-01", 5))
        again = client.post(COLLECT, json={"collection_id": "COL-01"}, headers=OPERATOR)
        self.assertEqual((again.status_code, again.json()["error"]["code"]), (409, "duplicate_collection"))
        # Without a source event, the fill reading that prompted the collection is used.
        second = client.post(COLLECT, json={"collection_id": "COL-02"}, headers=OPERATOR).json()
        self.assertEqual(second["source_event_id"], "s04-fill_level")

    def test_collection_access_and_validation(self):
        client = self.client(status(fill_level=90))
        body = {"collection_id": "COL-01"}
        self.assertEqual(client.post(COLLECT, json=body).status_code, 401)
        self.assertEqual(client.post(COLLECT, json=body, headers=VIEWER).status_code, 403)
        self.assertEqual(client.post(COLLECT.replace("01", "99"), json=body, headers=OPERATOR).status_code, 404)
        for bad in ({}, [], {"collection_id": "COL-1"}, {"collection_id": "collection"}, {"collection_id": 1},
                    {**body, "source_event_id": "bad id"}, {**body, "fill_before_pct": 10}, {**body, "worker": "x"}):
            with self.subTest(body=bad):
                self.assertEqual(client.post(COLLECT, json=bad, headers=OPERATOR).status_code, 400)
        self.assertEqual(self.repository.recorded, [])

    def test_database_error_returns_safe_503(self):
        client = self.client(error=psycopg.OperationalError("host db.invalid SELECT secret"))
        for method, path in (("GET", "/api/v1/s04/bins"), ("GET", "/api/v1/s04/bins/BIN-01"), ("GET", "/api/v1/s04/alerts"),
                             ("GET", "/api/v1/s04/collections"), ("POST", COLLECT)):
            with self.subTest(path=path):
                response = client.request(method, path, headers=OPERATOR,
                                          json={"collection_id": "COL-01"} if method == "POST" else None)
                self.assertEqual(response.status_code, 503)
                self.assertNotIn("db.invalid", response.text)
                self.assertNotIn("SELECT", response.text)


if __name__ == "__main__":
    unittest.main()

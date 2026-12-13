"""Pure S04 bin overview, alert and collection rules (US-01, US-04, AC-05..AC-07, AC-10)."""
from decimal import Decimal
import re
from app.entities.bin_command import BinCommandError

READING_FIELDS = ("event_id", "sensor_field", "value", "unit", "status", "observed_at", "received_at")
ACTUATORS = ("compactor", "warning_alarm", "bin_lock", "lid_motor")
COLLECTION_FIELDS = ("collection_id", "bin_id", "collected_at", "fill_before_pct", "fill_after_pct", "source_event_id")
COLLECTION_ID = re.compile(r"COL-[0-9]{2,60}")  # same shape as the database check
EVENT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")


def plain(value):
    """NUMERIC columns arrive as Decimal; return 90 rather than "90"."""
    if not isinstance(value, Decimal):
        return value
    return int(value) if value == value.to_integral_value() else float(value)


def _pick(row, fields):
    return {field: plain(row[field]) for field in fields}


def open_alerts(status):
    """Alerts that the bin's newest readings justify right now.

    Alerts are derived, never stored: a duplicate reading cannot raise a second
    one, and the next normal reading clears it. A collection clears every alert
    until a later reading arrives.
    """
    limits, readings, collection = status["thresholds"], status["readings"], status["last_collection"]
    open_s = status["lid_open_s"]
    rules = (
        ("full", "fill_level", lambda v: v >= limits["fill_trigger_pct"]),
        ("hot", "bin_temperature", lambda v: v > limits["temp_trigger_c"]),
        ("heavy", "bin_weight", lambda v: v >= limits["safe_weight_kg"]),
        ("lid_open", "lid_status", lambda v: v == "open" and open_s is not None and open_s >= limits["lid_close_after_s"]),
    )
    alerts = []
    for alert_type, field, breached in rules:
        reading = readings[field]
        if reading is None or not breached(reading["value"]):
            continue
        if collection is not None and reading["received_at"] <= collection["collected_at"]:
            continue
        alerts.append(dict(bin_id=status["bin_id"], alert_type=alert_type, source_event_id=reading["event_id"],
                           value=plain(reading["value"]), unit=reading["unit"], observed_at=reading["observed_at"]))
    return alerts


def overview(status):
    """Shape one repository bin_status row for the API; absent readings and reports stay None."""
    return dict(
        bin_id=status["bin_id"],
        thresholds={key: plain(value) for key, value in status["thresholds"].items() if key != "bin_id"},
        readings={field: _pick(row, READING_FIELDS) if row else None for field, row in status["readings"].items()},
        actuators={name: _pick(status["actuators"][name], ("reported_state", "command_id", "reported_at"))
                   if name in status["actuators"] else None for name in ACTUATORS},
        alerts=open_alerts(status),
        last_collection=collection(status["last_collection"]) if status["last_collection"] else None)


def collection(row):
    return _pick(row, COLLECTION_FIELDS)


def collection_request(payload):
    """Validate {"collection_id": "COL-01", "source_event_id": optional}."""
    if type(payload) is not dict or not {"collection_id"} <= set(payload) <= {"collection_id", "source_event_id"}:
        raise BinCommandError(400, "invalid_request", "Expected collection_id and optional source_event_id.")
    collection_id, source_event_id = payload["collection_id"], payload.get("source_event_id")
    if type(collection_id) is not str or not COLLECTION_ID.fullmatch(collection_id):
        raise BinCommandError(400, "invalid_request", "collection_id must look like COL-01.")
    if source_event_id is not None and (type(source_event_id) is not str or not EVENT_ID.fullmatch(source_event_id)):
        raise BinCommandError(400, "invalid_request", "source_event_id is not a valid event ID.")
    return collection_id, source_event_id

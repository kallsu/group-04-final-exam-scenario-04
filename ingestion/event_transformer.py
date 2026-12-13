import math
import re
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from telemetry_event import TelemetryEvent

# S04 bin sensors and the only unit each may carry (fixtures S04-X01..X04).
S04_UNITS = {"fill_level": "%", "bin_temperature": "deg C", "bin_weight": "kg", "lid_status": "enum"}
S04_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
S04_BIN_ID = re.compile(r"BIN-[0-9]{2,}")


class EventTransformer:
    """Validate Gateway envelopes and convert them into telemetry entities."""

    def validate(self, raw):
        """Reject malformed identities, timestamps, metrics, and value types."""
        if not isinstance(raw, dict) or raw.get("type") != "telemetry":
            raise ValueError("Expected a telemetry envelope")
        try:
            if not isinstance(raw["event_id"], str):
                raise ValueError("event_id must be a UUID string")
            UUID(raw["event_id"])
            if "trace_id" in raw:
                UUID(str(raw["trace_id"]))
            device, metric, value, timestamp = (raw[k] for k in ("device_id", "metric", "value", "timestamp"))
            if not isinstance(device, str) or not device.strip():
                raise ValueError("device_id must be a non-empty string")
            if type(timestamp) is not int or timestamp < 0:
                raise ValueError("timestamp must be a non-negative Unix timestamp")
            datetime.fromtimestamp(timestamp, timezone.utc)
            if metric in ("temperature", "pm25"):
                if type(value) not in (int, float) or not math.isfinite(value):
                    raise ValueError("numeric metric requires a finite number")
            elif metric in ("smoke", "leak"):
                if type(value) is not bool:
                    raise ValueError("Boolean metric requires a Boolean value")
            else:
                raise ValueError("Unknown metric")
            if raw.get("unit") is not None and not isinstance(raw["unit"], str):
                raise ValueError("unit must be a string or null")
        except (KeyError, TypeError, OverflowError, OSError) as exc:
            raise ValueError("Invalid telemetry envelope") from exc

    def transform(self, raw):
        """Convert a validated envelope without changing its original data."""
        metric, value = raw["metric"], raw["value"]
        return TelemetryEvent(event_id=UUID(raw["event_id"]), device_id=raw["device_id"],
                              metric=metric, observed_at=datetime.fromtimestamp(raw["timestamp"], timezone.utc),
                              numeric_value=Decimal(str(value)) if metric in ("temperature", "pm25") else None,
                              boolean_value=value if metric in ("smoke", "leak") else None,
                              unit=raw.get("unit"), raw_event=raw)

    #S04 bin telemetry (128-354/s04/{run_id}/telemetry/{device_id})

    def validate_s04(self, raw, run_id, topic_device_id):
        """Reject an S04 message unless every field matches the scenario contract.

        A rejected message never reaches the raw table (AC-12, AC-15, F-03).
        Extra fields, such as "failure" in the recovery fixtures, are allowed
        and kept in the raw payload.
        """
        if not isinstance(raw, dict):
            raise ValueError("Expected a JSON object")
        event_id = raw.get("event_id")
        if not isinstance(event_id, str) or not S04_ID.fullmatch(event_id):
            raise ValueError("event_id must be 1-64 letters, digits, '_' or '-'")
        if raw.get("run_id") != run_id:
            raise ValueError("run_id does not match the subscribed run")
        device_id = raw.get("device_id")
        if device_id != topic_device_id or not isinstance(device_id, str) or not S04_BIN_ID.fullmatch(device_id):
            raise ValueError("device_id must be a bin ID matching the topic")
        timestamp = raw.get("timestamp")
        if not isinstance(timestamp, str):
            raise ValueError("timestamp must be an ISO 8601 string")
        try:
            observed_at = datetime.fromisoformat(timestamp)
        except ValueError as exc:
            raise ValueError("timestamp must be an ISO 8601 string") from exc
        if observed_at.tzinfo is None:
            raise ValueError("timestamp must include a time zone")
        field = raw.get("sensor_field")
        if field not in S04_UNITS:
            raise ValueError("Unknown sensor_field")
        if raw.get("unit") != S04_UNITS[field]:
            raise ValueError(f"{field} must use unit {S04_UNITS[field]}")
        value = raw.get("value")
        if field == "lid_status":
            if value not in ("open", "closed"):
                raise ValueError("lid_status must be open or closed")
            return
        # bool is a subclass of int in Python, so check the exact type.
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError(f"{field} requires a finite number")
        if field == "fill_level" and not 0 <= value <= 100:
            raise ValueError("fill_level must be between 0 and 100")
        if field == "bin_weight" and value < 0:
            raise ValueError("bin_weight cannot be negative")

    def transform_s04(self, raw):
        """Convert a validated S04 message into a typed reading."""
        field, value = raw["sensor_field"], raw["value"]
        return TelemetryEvent(event_id=raw["event_id"], device_id=raw["device_id"], metric=field,
                              observed_at=datetime.fromisoformat(raw["timestamp"]).astimezone(timezone.utc),
                              numeric_value=None if field == "lid_status" else Decimal(str(value)),
                              boolean_value=None,
                              unit=raw["unit"], raw_event=raw, run_id=raw["run_id"],
                              text_value=value if field == "lid_status" else None)
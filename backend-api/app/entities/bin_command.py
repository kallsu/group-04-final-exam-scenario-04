"""Pure S04 bin command validation, safety/freshness rules (US-02) and state reports (US-05)."""
from datetime import timedelta
from decimal import Decimal
import re
from uuid import UUID
from app.entities.registration import RegistrationError


class BinCommandError(RegistrationError):
    def __init__(self, status, code, message, headers=None):
        super().__init__(status, code, message)
        self.headers = headers


def _number(value):
    return type(value) in (int, float, Decimal)


# command -> readings that must all be fresh and pass: (sensor_field, unit, test, condition text).
# Command names match fixtures S04-X01..X04 and the mapping S04-B01..B04.
RULES = {
    "compact": (
        ("fill_level", "%", lambda v: _number(v) and v >= 85, "fill level at least 85 %"),
        ("bin_weight", "kg", lambda v: _number(v) and v < 100, "weight below 100 kg"),
    ),
    "activate alarm": (
        ("bin_temperature", "deg C", lambda v: _number(v) and v > 60, "temperature above 60 deg C"),
    ),
    "lock deposits": (
        ("bin_weight", "kg", lambda v: _number(v) and v >= 100, "weight at least 100 kg"),
    ),
    "close lid": (
        ("lid_status", "enum", lambda v: v == "open", "lid open"),
    ),
}
# Readings dated this far ahead of the server clock are not trusted either.
FUTURE_TOLERANCE = timedelta(seconds=5)


def command_request(payload):
    if type(payload) is not dict or set(payload) != {"command"}:
        raise BinCommandError(400, "invalid_request", "Expected exactly command.")
    if payload["command"] not in RULES:
        raise BinCommandError(400, "invalid_request", "Unknown command; use one of: " + ", ".join(RULES) + ".")
    return payload["command"]


def required_fields(command):
    return [field for field, *_ in RULES[command]]


def check_rule(command, readings, now, max_age):
    """Return the source event IDs that satisfied the rule, or raise 409."""
    basis = []
    for field, unit, test, condition in RULES[command]:
        reading = readings.get(field)
        if reading is None:
            raise BinCommandError(409, "no_reading", f"No {field} reading is available for this bin.")
        # Age counts from when the server stored the reading, so a replayed fixture
        # with a fixed past timestamp is usable while it is the newest reading.
        observed_at = reading["observed_at"]
        received_at = reading.get("received_at") or observed_at
        if received_at.tzinfo is None or observed_at.tzinfo is None or now - received_at > max_age:
            raise BinCommandError(409, "stale_reading",
                                  f"The latest {field} reading is older than {int(max_age.total_seconds())} s.")
        if max(observed_at, received_at) - now > FUTURE_TOLERANCE:
            raise BinCommandError(409, "stale_reading", f"The latest {field} reading is dated in the future.")
        if reading["unit"] != unit or not test(reading["value"]):
            raise BinCommandError(409, "rule_not_met", f"Refused: {command} requires {condition}.")
        basis.append(reading["event_id"])
    return basis


# US-05: a command with no matching report within this window is timed_out.
COMMAND_TIMEOUT = timedelta(seconds=10)
# Device-reported states such as "on", "locked", "closed".
REPORTED_STATE = re.compile(r"[a-z][a-z0-9 _-]{0,31}")


def state_report(topic_device_id, payload):
    """Validate a device state report; return (command_id, reported_state, refused) or raise ValueError.

    Required: command_id (UUID), device_id (must match the topic) and
    reported_state. Optional: success, where false means the bin refused the
    command. Other fields, such as the simulated effect, are ignored.
    """
    if type(payload) is not dict:
        raise ValueError("State report must be a JSON object.")
    if payload.get("device_id") != topic_device_id:
        raise ValueError("State report device_id does not match its topic.")
    command_id, reported_state = payload.get("command_id"), payload.get("reported_state")
    if type(command_id) is not str or type(reported_state) is not str or not REPORTED_STATE.fullmatch(reported_state):
        raise ValueError("State report needs command_id and reported_state.")
    success = payload.get("success", True)
    if type(success) is not bool:
        raise ValueError("State report success must be true or false.")
    return str(UUID(command_id)), reported_state, not success


def command_status(command, now):
    """Effective state: observed or refused once reported, timed_out 10 s after requested_at, else pending."""
    if command["state"] == "observed":
        return "refused" if command.get("reason_code") == "device_refused" else "observed"
    return "timed_out" if now - command["requested_at"] >= COMMAND_TIMEOUT else "pending"

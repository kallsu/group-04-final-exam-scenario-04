
"""Publish fixed S04 assessment fixtures over MQTT."""

import argparse
import json
import re
from pathlib import Path
from uuid import uuid4

from mqtt_connection import MqttConnection


FIXTURE_FILE = (
    Path(__file__).resolve().parents[1]
    / "fixtures"
    / "scenario-cases.yml"
)


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument("case_id")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--local", action="store_true")
    parser.add_argument("--payload")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--dry-run", action="store_true")

    args = parser.parse_args()

    if not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}",
        args.run_id
    ):
        parser.error("Invalid run ID")

    if args.repeat < 1:
        parser.error("Repeat must be positive")

    data = json.loads(
        FIXTURE_FILE.read_text(encoding="utf-8")
    )

    fixtures = {
        item["id"]: item
        for item in data["fixtures"]
    }

    selected = args.case_id.upper()

    if selected not in fixtures:
        cases = {
            item["id"]: item
            for item in data["public_cases"]
        }

        case = cases.get(selected)

        if not case or len(case["fixture_ids"]) != 1:
            parser.error("Select a single fixture ID")

        selected = case["fixture_ids"][0]

    fixture = fixtures[selected]

    if fixture["kind"] not in (
        "valid_telemetry",
        "invalid_telemetry",
        "recovery"
    ):
        parser.error("This tool only injects telemetry")

    payload = dict(fixture["payload"])

    if args.payload:
        custom = json.loads(
            Path(args.payload).read_text(
                encoding="utf-8"
            )
        )

        if not isinstance(custom, dict):
            parser.error("Payload must be a JSON object")

        payload = custom

    payload["run_id"] = args.run_id

    device_id = payload.get("device_id")
    event_id = payload.get("event_id")

    if not isinstance(device_id, str) or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}",
        device_id
    ):
        parser.error("Invalid device ID")

    if not isinstance(event_id, str) or not event_id:
        parser.error("Missing event ID")

    topic = (
        f"128-354/s04/{args.run_id}"
        f"/telemetry/{device_id}"
    )

    message = json.dumps(
        payload,
        allow_nan=False
    )

    print("Fixture:", selected)
    print("Event ID:", event_id)
    print("Topic:", topic)
    print(json.dumps(payload, indent=2))

    if args.dry_run:
        print("[DRY RUN] Nothing published")
        return 0

    host = (
        "127.0.0.1"
        if args.local
        else "test.mosquitto.org"
    )

    port = 18884 if args.local else 1883

    connection = MqttConnection(
        f"s04-{args.run_id}-injector-{uuid4().hex[:8]}",
        host=host,
        port=port
    )

    try:
        connection.start()

        if not connection.connected.wait(15):
            raise ConnectionError("MQTT connection failed")

        for index in range(args.repeat):
            result = connection.client.publish(
                topic,
                message.encode("utf-8"),
                qos=1,
                retain=False
            )

            if result.rc != 0:
                raise RuntimeError("Publication failed")

            result.wait_for_publish(timeout=10)

            if not result.is_published():
                raise TimeoutError("Publication timed out")

            print(
                f"[PUBLISHED {index + 1}/{args.repeat}]",
                event_id
            )

    finally:
        connection.stop()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Continuous smart bin simulator for Scenario S04."""

import argparse
import json
import time
from pathlib import Path
from uuid import uuid4

from gateway.bin_mqtt import BinMQTT


def load_fixture(simulator, fixture_id):
    fixture_file = (
        Path(__file__).resolve().parents[1]
        / "fixtures"
        / "scenario-cases.yml"
    )

    data = json.loads(
        fixture_file.read_text(encoding="utf-8")
    )

    fixtures = {
        item["id"]: item
        for item in data["fixtures"]
    }

    fixture = fixtures.get(fixture_id.upper())

    if fixture is None:
        raise ValueError("Unknown fixture ID")

    if fixture["kind"] != "valid_telemetry":
        raise ValueError("Expected a valid telemetry fixture")

    payload = fixture["payload"]
    device_id = payload["device_id"]
    if "lid_status" in payload:
        field = "lid_status"
        value = payload["lid_status"]
    else:
        field = payload["sensor_field"]
        value = payload["value"]

    with simulator._lock:
        smart_bin = simulator.bins[device_id]

        if field == "fill_level":
            smart_bin.fill_level = value

        elif field == "bin_temperature":
            smart_bin.temperature = value

        elif field == "bin_weight":
            smart_bin.weight = value

        elif field == "lid_status":
            if value == "open":
                duration = float(payload.get("open_duration_s", 0))
                smart_bin.open_lid(time.monotonic() - duration)
            elif value == "closed":
                smart_bin.close_lid()
            else:
                raise ValueError("Invalid lid status")

        else:
            raise ValueError("Unknown sensor field")

        if "weight_kg" in payload:
            smart_bin.weight = payload["weight_kg"]

        print("[FIXTURE LOADED]", fixture_id)
        print(json.dumps(smart_bin.get_status()))



def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--run-id",
        default=None
    )

    parser.add_argument(
        "--local",
        action="store_true"
    )

    parser.add_argument(
        "--interval",
        type=float,
        default=5
    )
    parser.add_argument(
        "--scenario",
        choices=["normal", "full", "hot", "heavy", "open"],
        default="normal"
    )
    parser.add_argument(
        "--fixture",
        default=None,
        help="Load an assessment fixture into the simulator"
    )
    args = parser.parse_args()

    if args.interval <= 0:
        parser.error("Interval must be positive")

    run_id = args.run_id or uuid4().hex
    simulator = BinMQTT(run_id)
    smart_bin = simulator.bins["BIN-01"]

    if args.scenario == "full":
        smart_bin.fill_level = 90
        smart_bin.weight = 80

    elif args.scenario == "hot":
        smart_bin.temperature = 65

    elif args.scenario == "heavy":
        smart_bin.weight = 110

    elif args.scenario == "open":
        smart_bin.open_lid()
    if args.fixture:
        load_fixture(simulator, args.fixture)
    if args.local:
        simulator.connection.host = "127.0.0.1"
        simulator.connection.port = 18884

    print("=" * 45)
    print("SMART WASTE MANAGEMENT SIMULATOR")
    print("=" * 45)
    print("Run ID:", run_id)
    print("Broker:", simulator.connection.host)
    print("Port:", simulator.connection.port)
    print("Devices: BIN-01, BIN-02")
    print("Press Ctrl+C to stop")
    print("=" * 45)

    try:
        simulator.start()

        if not simulator.connection.connected.wait(15):
            print("MQTT connection failed")
            return 1

        print("[CONNECTED] MQTT broker")

        while True:
            simulator.check_lid_timers()

            for device_id in simulator.bins:
                simulator.publish_telemetry(device_id)

            time.sleep(args.interval)

    except KeyboardInterrupt:
        print("\n[STOPPED] Simulator")

    finally:
        simulator.stop()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

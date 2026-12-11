
"""Continuous smart bin simulator for Scenario S04."""

import argparse
import time
from uuid import uuid4

from gateway.bin_mqtt import BinMQTT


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

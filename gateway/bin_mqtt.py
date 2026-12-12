
"""MQTT transport for the S04 smart bin simulator."""

import json
import re
import time
from datetime import datetime, timezone
from uuid import uuid4
from threading import RLock
from mqtt_connection import MqttConnection
from devices.smart_bin import SmartBin


BROKER_HOST = "test.mosquitto.org"
BROKER_PORT = 1883
QOS = 1


class BinMQTT:
    def __init__(self, run_id, role="simulator"):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", run_id):
            raise ValueError("Invalid run ID")

        self.run_id = run_id
        self.topic_root = f"128-354/s04/{run_id}"
        self.client_id = f"s04-{run_id}-{role}"

        self.bins = {
            "BIN-01": SmartBin("BIN-01"),
            "BIN-02": SmartBin("BIN-02", fill_level=30)
        }

        self.processed_commands = {}
        self._lock = RLock()
        self.connection = MqttConnection(
            self.client_id,
            on_connect=self._on_connect,
            on_message=self._on_message,
            host=BROKER_HOST,
            port=BROKER_PORT
        )
    def reset(self):
        with self._lock:
            self.bins = {
                "BIN-01": SmartBin("BIN-01"),
                "BIN-02": SmartBin("BIN-02", fill_level=30)
            }
            self.processed_commands.clear()
            print("[RESET] Simulator restored")
    def start(self):
        self.connection.start()

    def stop(self):
        self.connection.stop()

    def telemetry_topic(self, device_id):
        return f"{self.topic_root}/telemetry/{device_id}"

    def command_topic(self, device_id):
        return f"{self.topic_root}/command/{device_id}"

    def state_topic(self, device_id):
        return f"{self.topic_root}/state/{device_id}"

    def check_lid_timers(self, now=None):
        with self._lock:
            for device_id, smart_bin in self.bins.items():
                if smart_bin.lid_closure_due(now):
                    smart_bin.close_lid()
                    print(f"[AUTO CLOSE] {device_id}: Lid closed")
                    
    def generate_telemetry(self, device_id):
        with self._lock:
            return self._generate_telemetry(device_id)

    def _generate_telemetry(self, device_id):
        smart_bin = self.bins[device_id]

        units = {
            "fill_level": "%",
            "bin_temperature": "deg C",
            "bin_weight": "kg",
            "lid_status": "enum"
        }

        events = []

        for sensor, value in smart_bin.get_readings().items():
            event = {
                "event_id": str(uuid4()),
                "run_id": self.run_id,
                "device_id": device_id,
                "timestamp": datetime.now(
                    timezone.utc
                ).isoformat().replace("+00:00", "Z"),
                "sensor_field": sensor,
                "value": value,
                "unit": units[sensor]
            }

            events.append(event)
            if sensor == "lid_status":
                event["open_duration_s"] = int(
                    smart_bin.lid_open_duration()
                )

        return events


    def publish_telemetry(self, device_id):
        if not self.connection.connected.is_set():
            raise ConnectionError("MQTT is not connected")

        events = self.generate_telemetry(device_id)

        for event in events:
            topic = self.telemetry_topic(device_id)
            payload = json.dumps(event).encode("utf-8")

            result = self.connection.client.publish(
                topic,
                payload,
                qos=QOS,
                retain=False
            )

            result.wait_for_publish(timeout=10)

            if not result.is_published():
                raise TimeoutError("MQTT publication timed out")

            print(f"[PUBLISHED] {topic}")
            print(json.dumps(event))

        return events


    def _on_connect(self, client):
        for device_id in self.bins:
            client.subscribe(
                self.command_topic(device_id),
                qos=QOS
            )

            print(f"[SUBSCRIBED] {self.command_topic(device_id)}")

    def _on_message(self, client, message):
        with self._lock:
            self._handle_message(client, message)

    def _handle_message(self, client, message):
        if message.retain:
            return

        try:
            payload = json.loads(message.payload.decode("utf-8"))

            device_id = message.topic.split("/")[-1]

            if device_id not in self.bins:
                return

            if message.topic != self.command_topic(device_id):
                return

            if not isinstance(payload, dict):
                return

            if payload.get("run_id") != self.run_id:
                return

            if payload.get("device_id") != device_id:
                return

            command_id = payload.get("command_id") or payload.get("event_id")

            if not isinstance(command_id, str) or not command_id:
                return

            command = payload.get("command")

            if not isinstance(command, str):
                return

            key = (device_id, command_id)

            if key in self.processed_commands:
                print(f"[DUPLICATE] {command_id}")
                return

            smart_bin = self.bins[device_id]

            actions = {
                "compact": smart_bin.compact,
                "activate alarm": smart_bin.activate_alarm,
                "lock deposits": smart_bin.lock_deposits,
                "close lid": smart_bin.close_lid
            }

            if command not in actions:
                print("[REJECTED] Unknown command")
                return

            success = actions[command]()
            self.processed_commands[key] = success

            print(f"[COMMAND] {device_id}: {command}")
            print(f"[RESULT] {success}")
            print(json.dumps(smart_bin.get_status()))
            self.publish_state(
                device_id,
                command_id,
                command,
                success
            )

        except (ValueError, TypeError):
            print("[REJECTED] Invalid command payload")


    def publish_state(self, device_id, command_id, command, success):
        smart_bin = self.bins[device_id]

        states = {
            "compact": smart_bin.compactor,
            "activate alarm": smart_bin.alarm,
            "lock deposits": smart_bin.lock_status,
            "close lid": smart_bin.lid_status
        }

        report = {
            "event_id": str(uuid4()),
            "run_id": self.run_id,
            "device_id": device_id,
            "command_id": command_id,
            "command": command,
            "success": success,
            "reported_state": states.get(command),
            "timestamp": datetime.now(
                timezone.utc
            ).isoformat().replace("+00:00", "Z"),
            "state": smart_bin.get_status()
        }

        result = self.connection.client.publish(
            self.state_topic(device_id),
            json.dumps(report).encode("utf-8"),
            qos=QOS,
            retain=False
        )

        if result.rc == 0:
            print("[STATE QUEUED]", json.dumps(report))
        else:
            print("[STATE FAILED]", result.rc)

        return report

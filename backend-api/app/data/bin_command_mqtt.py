"""S04 command transport: publishes QoS 1 UTF-8 JSON commands to
128-354/s04/{run_id}/command/{device_id} and, on the same connection, receives
device reports from 128-354/s04/{run_id}/state/{device_id}."""
import json
import logging
import os
import re
import paho.mqtt.client as mqtt
from mqtt_connection import MqttConnection

COMMAND_TOPIC = "128-354/s04/{run_id}/command/{device_id}"
STATE_TOPIC = "128-354/s04/{run_id}/state/{device_id}"
# Topic segments must never carry MQTT wildcards or separators (+, #, /).
TOPIC_SEGMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")


class BinCommandMqtt:
    def __init__(self, connection_factory=MqttConnection):
        # Defaults target the local Compose broker; the assessed run sets
        # S04_MQTT_HOST=test.mosquitto.org and a fresh S04_RUN_ID.
        self.run_id = os.getenv("S04_RUN_ID", "synthetic-run-01")
        if not TOPIC_SEGMENT.fullmatch(self.run_id):
            raise ValueError("S04_RUN_ID must be 1-64 letters, digits, '_' or '-'.")
        self._state = lambda device_id, payload: None
        self.state_prefix = STATE_TOPIC.format(run_id=self.run_id, device_id="")
        self.connection = connection_factory(f"s04-{self.run_id}-backend", self._on_connect, self._on_message,
            host=os.getenv("S04_MQTT_HOST", "public-broker"),
            port=int(os.getenv("S04_MQTT_PORT", "1883")))

    @property
    def connected(self):
        return self.connection.connected.is_set()

    def start(self, on_state):
        self._state = on_state
        self.connection.start()

    def _on_connect(self, client):
        # Runs on every (re)connection, so the subscription survives broker restarts.
        client.subscribe(self.state_prefix + "+", qos=1)

    def _on_message(self, client, message):
        # Paho's network thread calls this; nothing may escape and stop the loop.
        if getattr(message, "retain", False) or not message.topic.startswith(self.state_prefix):
            return
        device_id = message.topic[len(self.state_prefix):]
        if not TOPIC_SEGMENT.fullmatch(device_id):
            return
        try:
            payload = json.loads(message.payload.decode("utf-8"))
        except (ValueError, UnicodeDecodeError, AttributeError):
            logging.warning("Discarded malformed S04 state report")
            return
        try:
            self._state(device_id, payload)
        except Exception:
            # e.g. a database outage while recording the report.
            logging.exception("S04 state report could not be recorded")

    def stop(self):
        self.connection.stop()

    def publish(self, payload, timeout=2):
        device_id = payload.get("device_id")
        if not self.connected or type(device_id) is not str or not TOPIC_SEGMENT.fullmatch(device_id):
            return False
        topic = COMMAND_TOPIC.format(run_id=self.run_id, device_id=device_id)
        try:
            result = self.connection.client.publish(topic, json.dumps(payload).encode("utf-8"), qos=1, retain=False)
            if result.rc != mqtt.MQTT_ERR_SUCCESS:
                return False
            result.wait_for_publish(timeout=timeout)
            return result.is_published()
        except (RuntimeError, ValueError, OSError):
            return False

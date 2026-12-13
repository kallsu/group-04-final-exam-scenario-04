import json
import logging
import os
from queue import Full
from uuid import UUID

import paho.mqtt.client as mqtt

from message_trace import MessageTrace


class Subscriber:
    """Receive Gateway messages and enqueue valid telemetry with its trace."""

    def __init__(self, host, port, queue, store, transformer, index, subscribers, s04_run_id=None):
        self.host, self.port, self.queue = host, port, queue
        self.store, self.transformer = store, transformer
        self.s04_run_id = s04_run_id
        if s04_run_id:
            # S04: client and topic names follow the scenario's MQTT contract.
            self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"s04-{s04_run_id}-ingestion-{index}")
            self.client.on_connect = self.on_connect
            self.client.on_message = self.on_message
            self.topic_prefix = f"128-354/s04/{s04_run_id}/telemetry/"
            self.topic = self.topic_prefix + "+"
            return
        run_id = os.getenv("PUBLIC_MQTT_RUN_ID")
        namespace = f"iot-class/{run_id}/gw" if run_id else "my-house/gw"
        client_id = f"{run_id}-ingestion-{index}" if run_id else f"ingestion-{index}"
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
        self.client.on_connect = self.on_connect
        self.client.on_message = self.on_message
        self.topic = f"$share/ingestion/{namespace}/out" if subscribers > 1 else f"{namespace}/out"

    def on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            logging.error("MQTT connection failed: %s", reason_code)
            return
        client.subscribe(self.topic, qos=1)
        logging.info("Subscribed to %s", self.topic)

    def on_message(self, client, userdata, message):
        if self.s04_run_id:
            self.on_s04_message(message)
            return
        # Recognised Gateway control events are deliberately outside telemetry.
        try:
            raw = json.loads(message.payload)
        except (UnicodeDecodeError, json.JSONDecodeError):
            raw = None
        if isinstance(raw, dict) and raw.get("type") in ("status", "status_snapshot", "command_sent", "error"):
            return
        event_id, trace_id = None, None
        if isinstance(raw, dict):
            try:
                event_id = UUID(str(raw.get("event_id")))
            except (ValueError, TypeError):
                pass
            try:
                trace_id = UUID(str(raw.get("trace_id")))
            except (ValueError, TypeError):
                pass
        device_id = raw.get("device_id") if isinstance(raw, dict) and isinstance(raw.get("device_id"), str) else None
        trace = MessageTrace(event_id, trace_id, device_id, raw)
        trace.record(self.store, "mqtt_received", "succeeded")
        try:
            self.transformer.validate(raw)
        except (ValueError, TypeError) as exc:
            trace.record(self.store, "message_rejected", "rejected", error=exc)
            return
        trace.record(self.store, "message_validated", "succeeded")
        try:
            # The lock prevents a worker from recording a stage before enqueue.
            with trace.lock:
                trace.mark_enqueued()
                self.queue.put_nowait((raw, trace))
                trace.record(self.store, "queue_enqueued", "succeeded")
        except Full as exc:
            trace.record(self.store, "queue_enqueue_failed", "failed", error=exc)

    def on_s04_message(self, message):
        """Validate one S04 bin message and queue it; rejected ones get only trace rows."""
        if getattr(message, "retain", False) or not message.topic.startswith(self.topic_prefix):
            return
        topic_device_id = message.topic[len(self.topic_prefix):]
        try:
            raw = json.loads(message.payload)
        except (UnicodeDecodeError, json.JSONDecodeError):
            raw = None
        event_id = raw.get("event_id") if isinstance(raw, dict) else None
        # Keep a usable ID on the trace even when the message is rejected.
        if not isinstance(event_id, str) or not event_id.strip() or len(event_id) > 64:
            event_id = None
        trace = MessageTrace(event_id, None, topic_device_id, raw, run_id=self.s04_run_id)
        trace.record(self.store, "mqtt_received", "succeeded")
        try:
            self.transformer.validate_s04(raw, self.s04_run_id, topic_device_id)
        except (ValueError, TypeError) as exc:
            trace.record(self.store, "message_rejected", "rejected", error=exc)
            return
        trace.record(self.store, "message_validated", "succeeded")
        try:
            with trace.lock:
                trace.mark_enqueued()
                self.queue.put_nowait((raw, trace))
                trace.record(self.store, "queue_enqueued", "succeeded")
        except Full as exc:
            trace.record(self.store, "queue_enqueue_failed", "failed", error=exc)

    def run(self):
        """Run the subscriber network loop, reconnecting after broker outages."""
        self.client.connect_async(self.host, self.port, keepalive=60)
        self.client.loop_forever(retry_first_connection=True)
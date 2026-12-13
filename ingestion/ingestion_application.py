import logging
import os
import re
from queue import Queue
from threading import Thread
from time import monotonic

from psycopg_pool import ConnectionPool

from database import Database
from event_transformer import EventTransformer
from subscriber import Subscriber
from worker import Worker


class IngestionApplication:
    """Configure one shared queue and connection pool for subscriber workers."""

    def positive_int(self, name, default):
        """Read a positive integer setting, warning when a default is used."""
        value = os.getenv(name)
        try:
            result = int(value)
            if result > 0:
                return result
        except (TypeError, ValueError):
            pass
        logging.warning("%s missing or invalid; using %s", name, default)
        return default

    def run(self):
        """Start the configured threads and wait for their network loops."""
        database_url = os.getenv("DATABASE_URL")
        if not database_url:
            raise RuntimeError("DATABASE_URL is required")
        host = os.getenv("MQTT_HOST", "public-broker")
        if not os.getenv("MQTT_HOST"):
            logging.warning("MQTT_HOST missing; using public-broker")
        port = self.positive_int("MQTT_PORT", 1883)
        subscribers = self.positive_int("SUBSCRIBER_THREADS", 1)
        workers = self.positive_int("TRANSFORMER_THREADS", 1)
        queue = Queue()
        # A single pool is shared by all subscriber and transformer threads.
        with ConnectionPool(database_url, min_size=1, max_size=max(4, subscribers + workers), timeout=5) as pool:
            store = Database(pool, fail_write_event_id=os.getenv("S04_FAIL_SQL_WRITE_ONCE") or None)
            transformer = EventTransformer()
            for index in range(workers):
                Thread(target=Worker(queue, store, transformer).run, name=f"transformer-{index + 1}", daemon=True).start()
            threads = []
            clients = []
            try:
                for index in range(subscribers):
                    subscriber = Subscriber(host, port, queue, store, transformer, index + 1, subscribers)
                    clients.append(subscriber.client)
                    # Disconnect normally releases loop_forever. Daemon mode is
                    # a fallback if an unavailable broker delays its shutdown.
                    thread = Thread(target=subscriber.run, name=f"subscriber-{index + 1}", daemon=True)
                    thread.start()
                    threads.append(thread)
                # S04: one more subscriber for the scoped bin telemetry topic,
                # only when a run ID is configured (compose sets one).
                s04_run_id = os.getenv("S04_RUN_ID")
                if s04_run_id:
                    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", s04_run_id):
                        raise RuntimeError("S04_RUN_ID must be 1-64 letters, digits, '_' or '-'")
                    s04 = Subscriber(os.getenv("S04_MQTT_HOST", "public-broker"),
                                     self.positive_int("S04_MQTT_PORT", 1883),
                                     queue, store, transformer, 1, 1, s04_run_id=s04_run_id)
                    clients.append(s04.client)
                    thread = Thread(target=s04.run, name="subscriber-s04", daemon=True)
                    thread.start()
                    threads.append(thread)
                for thread in threads:
                    thread.join()
            finally:
                # Stop MQTT callbacks before the shared pool context closes.
                for client in clients:
                    try:
                        client.disconnect()
                    except Exception as exc:
                        logging.warning("Subscriber disconnect failed: %s", type(exc).__name__)
                deadline = monotonic() + 2
                for thread in threads:
                    thread.join(timeout=max(0, deadline - monotonic()))
import logging
from threading import current_thread
from time import monotonic


class Worker:
    """Transform queued telemetry and record its committed database outcome."""

    def __init__(self, queue, store, transformer):
        self.queue, self.store, self.transformer = queue, store, transformer

    def process(self, raw, trace):
        """Process exactly one queued message and record every terminal outcome."""
        name = current_thread().name
        s04 = trace.run_id is not None
        if s04 and not self.store_raw(raw, trace, name):
            return
        with trace.lock:
            wait = max(0, int((monotonic() - trace.enqueued_at) * 1000))
            trace.record(self.store, "transform_started", "started", worker_name=name, duration_ms=wait)
        try:
            event = self.transformer.transform_s04(raw) if s04 else self.transformer.transform(raw)
        except Exception as exc:
            trace.record(self.store, "transform_failed", "failed", worker_name=name, error=exc)
            return
        trace.record(self.store, "transform_succeeded", "succeeded", worker_name=name)
        trace.record(self.store, "database_write_started", "started", worker_name=name)
        started = monotonic()
        try:
            inserted = self.store.insert(event)
        except Exception as exc:
            # Avoid persisting database exception text, which may contain credentials.
            error = RuntimeError(f"Database write failed ({type(exc).__name__})")
            trace.record(self.store, "database_write_failed", "failed", worker_name=name,
                         duration_ms=max(0, int((monotonic() - started) * 1000)), error=error)
            return
        trace.record(self.store, "database_inserted" if inserted else "database_duplicate",
                     "succeeded" if inserted else "duplicate", worker_name=name,
                     duration_ms=max(0, int((monotonic() - started) * 1000)))

    def store_raw(self, raw, trace, name):
        """S04: commit the validated message to the raw table before transform.

        Returns False when processing must stop: a duplicate event ID (F-01,
        no duplicate effect) or a failed raw write. Because the raw row is
        committed first, a later typed-write failure leaves it in place (F-02).
        """
        try:
            inserted = self.store.insert_raw(raw, received_at=trace.received_at)
        except Exception as exc:
            error = RuntimeError(f"Raw write failed ({type(exc).__name__})")
            trace.record(self.store, "raw_write_failed", "failed", worker_name=name, error=error)
            return False
        if not inserted:
            trace.record(self.store, "raw_duplicate", "duplicate", worker_name=name)
            return False
        trace.record(self.store, "raw_inserted", "succeeded", worker_name=name)
        return True

    def run(self):
        """Consume each queue entry once, continuing after unexpected errors."""
        while True:
            raw, trace = self.queue.get()
            try:
                self.process(raw, trace)
            except Exception:
                logging.exception("Unexpected worker error")
            finally:
                self.queue.task_done()
import json
import logging
from threading import Lock

from psycopg.types.json import Jsonb


class Database:
    """Persist raw envelopes, typed telemetry and trace records using a shared pool.

    S04 stores each reading in two stages, each in its own transaction:
      1. insert_raw() -> raw_telemetry_events  (the validated envelope as received)
      2. insert()     -> telemetry_events      (typed columns after transform)
    Because they commit separately, a failed typed write leaves the raw row in
    place. That is the "raw present, SQL absent" result F-02 (AC-14) asks for.
    """

    def __init__(self, pool, fail_write_event_id=None):
        self.pool = pool
        self.logger = logging.getLogger("ingestion")
        # F-02 (S04-X24) documented fault: when set, the typed write for this
        # one event ID fails exactly once. Off unless S04_FAIL_SQL_WRITE_ONCE is set.
        self._fail_write_event_id = fail_write_event_id
        self._fault_lock = Lock()

    def record_stage(self, row):
        """Log every stage and attempt to persist it without hiding outages."""
        level = logging.WARNING if row["outcome"] in ("rejected", "duplicate") else logging.ERROR if row["outcome"] == "failed" else logging.INFO
        self.logger.log(level, json.dumps({k: str(v) if v is not None else None for k, v in row.items() if k not in ("details",)}))
        try:
            with self.pool.connection() as conn:
                conn.execute("""INSERT INTO ingestion_trace_events
                    (trace_id,event_id,run_id,stage,outcome,occurred_at,device_id,worker_name,duration_ms,error_type,error_message,details)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    # event_id is TEXT in the S04 schema; str() also accepts the
                    # UUID objects the baseline subscriber still produces.
                    # run_id is optional: row.get() returns None until the trace
                    # code starts passing it.
                    (row["trace_id"], _text_or_none(row["event_id"]), row.get("run_id"), row["stage"], row["outcome"], row["occurred_at"], row["device_id"], row["worker_name"], row["duration_ms"], row["error_type"], row["error_message"], Jsonb(row["details"])))
        except Exception as exc:
            self.logger.error("Trace persistence unavailable at stage %s (%s)", row["stage"], type(exc).__name__)

    def insert_raw(self, raw, received_at=None):
        """Commit one validated envelope; return False if its event ID already exists.

        Call this after validation and before transform. Rejected messages never
        reach it, so they leave no raw row (AC-12, AC-15). A repeated event ID
        returns False, so the caller can skip the typed insert (AC-13, F-01).
        """
        columns = "event_id,run_id,device_id,raw_event"
        values = [str(raw["event_id"]), raw.get("run_id"), raw["device_id"], Jsonb(raw)]
        if received_at is not None:
            columns += ",received_at"
            values.append(received_at)
        placeholders = ",".join(["%s"] * len(values))
        with self.pool.connection() as conn:
            result = conn.execute(f"INSERT INTO raw_telemetry_events ({columns}) VALUES ({placeholders}) ON CONFLICT (event_id) DO NOTHING", values)
            inserted = result.rowcount == 1
        return inserted

    def insert(self, event):
        """Commit one typed reading and return False for an existing event ID."""
        with self._fault_lock:
            if self._fail_write_event_id and str(event.event_id) == self._fail_write_event_id:
                self._fail_write_event_id = None
                raise RuntimeError("Injected SQL write failure (S04-X24)")
        # getattr keeps this working before telemetry_event.py gains the new
        # S04 fields: run_id (scoped reset) and text_value (lid_status enum).
        columns = "event_id,run_id,device_id,metric,observed_at,numeric_value,boolean_value,text_value,unit,raw_event"
        values = [str(event.event_id), getattr(event, "run_id", None), event.device_id, event.metric, event.observed_at,
                  event.numeric_value, event.boolean_value, getattr(event, "text_value", None), event.unit, Jsonb(event.raw_event)]
        if event.received_at is not None:
            columns += ",received_at"
            values.append(event.received_at)
        placeholders = ",".join(["%s"] * len(values))
        # The connection context commits before this method reports success.
        with self.pool.connection() as conn:
            result = conn.execute(f"INSERT INTO telemetry_events ({columns}) VALUES ({placeholders}) ON CONFLICT (event_id) DO NOTHING", values)
            inserted = result.rowcount == 1
        return inserted


def _text_or_none(value):
    return None if value is None else str(value)
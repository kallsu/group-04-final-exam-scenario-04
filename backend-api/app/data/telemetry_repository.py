import logging
import os
import psycopg
from psycopg.rows import dict_row


class TelemetryRepository:
    """Read telemetry and trace rows using parameterised PostgreSQL queries."""
    def __init__(self):
        self.url = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@postgres:5432/postgres")
        if not os.getenv("DATABASE_URL"):
            logging.warning("DATABASE_URL is missing; using the local Compose default")

    def _connection(self):
        return psycopg.connect(self.url, row_factory=dict_row, connect_timeout=5)

    def health(self):
        """Check database connectivity."""
        with self._connection() as conn:
            conn.execute("SELECT 1")

    def _where(self, filters, time_column):
        # Column names come from a fixed server-side allowlist, never from SQL input.
        # S04: run_id added so evidence and resets can be scoped to one synthetic run.
        clauses, values = [], []
        for key, value in filters.items():
            if value is None:
                continue
            column = time_column if key in ("start", "end") else key
            if column not in {"device_id", "metric", "run_id", "trace_id", "event_id", "stage", "outcome", "observed_at", "occurred_at"}:
                raise ValueError("Unsupported filter")
            operator = ">=" if key == "start" else "<" if key == "end" else "="
            clauses.append(f"{column} {operator} %s")
            # event_id is TEXT in the S04 schema; str() also accepts UUID objects.
            values.append(str(value) if key == "event_id" else value)
        return (" WHERE " + " AND ".join(clauses) if clauses else ""), values

    def history(self, filters, limit, offset):
        """Return a stable page and the matching count."""
        where, args = self._where(filters, "observed_at")
        # S04: text_value carries lid_status ("open"/"closed"); run_id identifies the run.
        columns = "event_id, run_id, device_id, metric, observed_at, received_at, numeric_value, boolean_value, text_value, unit"
        with self._connection() as conn:
            # Repeatable read keeps the count and page consistent during inserts.
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            total = conn.execute("SELECT count(*) AS n FROM telemetry_events" + where, args).fetchone()["n"]
            rows = conn.execute("SELECT " + columns + " FROM telemetry_events" + where + " ORDER BY observed_at ASC, event_id ASC LIMIT %s OFFSET %s", [*args, limit, offset]).fetchall()
        return rows, total

    def latest(self, filters):
        """Return the newest reading for each device and metric."""
        # S04: event_id is returned so the phone dashboard can show the source
        # event ID next to the value (AC-01: "phone browser shows the same ID").
        where, args = self._where(filters, "observed_at")
        with self._connection() as conn:
            return conn.execute("SELECT DISTINCT ON (device_id, metric) event_id, device_id, metric, observed_at, numeric_value, boolean_value, text_value, unit FROM telemetry_events" + where + " ORDER BY device_id, metric, observed_at DESC, event_id DESC", args).fetchall()

    def traces(self, filters, limit, offset):
        """Return newest trace stages and the matching count."""
        where, args = self._where(filters, "occurred_at")
        with self._connection() as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            total = conn.execute("SELECT count(*) AS n FROM ingestion_trace_events" + where, args).fetchone()["n"]
            rows = conn.execute("SELECT trace_event_id, trace_id, event_id, stage, outcome, occurred_at, device_id, worker_name, duration_ms, error_type, error_message, details FROM ingestion_trace_events" + where + " ORDER BY occurred_at DESC, trace_event_id DESC LIMIT %s OFFSET %s", [*args, limit, offset]).fetchall()
        return rows, total

    def event(self, event_id):
        """Return the raw row, typed row and trace stages for one event ID.

        This is the "raw row and SQL row for event ID X" lookup that every S04
        acceptance case asks for. A missing stage comes back as None, which is
        itself evidence: F-02 expects raw present and typed None; F-03 expects
        both None.
        """
        event_id = str(event_id)
        with self._connection() as conn:
            # One read-only snapshot, so the three answers describe the same moment.
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            raw = conn.execute(
                "SELECT event_id, run_id, device_id, received_at, raw_event FROM raw_telemetry_events WHERE event_id = %s",
                (event_id,)).fetchone()
            typed = conn.execute(
                "SELECT event_id, run_id, device_id, metric, observed_at, received_at, numeric_value, boolean_value, text_value, unit FROM telemetry_events WHERE event_id = %s",
                (event_id,)).fetchone()
            stages = conn.execute(
                "SELECT stage, outcome, occurred_at, error_type, error_message FROM ingestion_trace_events WHERE event_id = %s ORDER BY occurred_at, trace_event_id",
                (event_id,)).fetchall()
        return dict(event_id=event_id, raw=raw, processed=typed, stages=stages)
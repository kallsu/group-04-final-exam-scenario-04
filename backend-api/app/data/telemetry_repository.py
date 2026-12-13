import logging
import os
import psycopg
from psycopg.rows import dict_row


# Each S04 command drives one actuator (S04-B01..B04, fixtures S04-X01..X04).
ACTUATOR_FOR_COMMAND = {
    "compact": "compactor",
    "activate alarm": "warning_alarm",
    "lock deposits": "bin_lock",
    "close lid": "lid_motor",
}

# Every table holding run data, children before parents so foreign keys
# never block a delete. reset_run() clears these and nothing else.
S04_RUN_TABLES = (
    "bin_alerts",
    "actuator_state_reports",
    "actuator_commands",
    "collection_records",
    "telemetry_events",
    "raw_telemetry_events",
    "ingestion_trace_events",
)

S04_READING_COLUMNS = "event_id, device_id, metric, observed_at, received_at, numeric_value, boolean_value, text_value, unit, status"
S04_SENSOR_FIELDS = ("fill_level", "bin_temperature", "bin_weight", "lid_status")
S04_COLLECTION_COLUMNS = "collection_id, bin_id, collected_at, fill_before_pct, fill_after_pct, source_event_id"

# A fill reading may carry the bin's weight from the same moment as weight_kg
# (S04-X01). It counts as a weight reading when it is a non-negative number.
S04_WEIGHT_SQL = """
    SELECT event_id, device_id, 'bin_weight' AS metric, observed_at, received_at,
           CASE WHEN metric = 'bin_weight' THEN numeric_value ELSE (raw_event->>'weight_kg')::numeric END AS numeric_value,
           NULL::boolean AS boolean_value, NULL::text AS text_value,
           CASE WHEN metric = 'bin_weight' THEN unit ELSE 'kg' END AS unit, status
    FROM telemetry_events
    WHERE device_id = %s
      AND (metric = 'bin_weight'
           OR (metric = 'fill_level'
               AND CASE WHEN jsonb_typeof(raw_event->'weight_kg') = 'number'
                        THEN (raw_event->>'weight_kg')::numeric >= 0 ELSE false END))
    ORDER BY observed_at DESC, (metric = 'bin_weight') DESC, event_id DESC LIMIT 1"""


class TelemetryRepository:
    """Read telemetry and trace rows using parameterised PostgreSQL queries."""
    def __init__(self):
        self.url = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@postgres:5432/postgres")
        if not os.getenv("DATABASE_URL"):
            logging.warning("DATABASE_URL is missing; using the local Compose default")

    def _connection(self):
        # TimeZone=UTC: every timestamp comes back as a timezone-aware UTC
        # datetime, as the backend contract requires.
        return psycopg.connect(self.url, row_factory=dict_row, connect_timeout=5, options="-c TimeZone=UTC")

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

    def record_collection(self, collection_id, bin_id, fill_before_pct=None, fill_after_pct=0,
                          source_event_id=None, run_id=None):
        """Record a bin collection and clear its open alerts in ONE transaction (US-04, AC-10).

        Both happen or neither does, so the next crew never sees a collected bin
        that still shows old alerts. A repeated collection_id returns
        inserted=False and changes nothing.
        """
        with self._connection() as conn:
            row = conn.execute(
                """INSERT INTO collection_records (collection_id, run_id, bin_id, fill_before_pct, fill_after_pct, source_event_id)
                   VALUES (%s, %s, %s, %s, %s, %s)
                   ON CONFLICT (collection_id) DO NOTHING
                   RETURNING collection_id, bin_id, collected_at, fill_before_pct, fill_after_pct, source_event_id""",
                (collection_id, run_id, bin_id, fill_before_pct, fill_after_pct, source_event_id)).fetchone()
            if row is None:
                return dict(inserted=False, collection=None, alerts_cleared=0)
            cleared = conn.execute(
                """UPDATE bin_alerts SET cleared_at = %s, cleared_by_collection_id = %s
                   WHERE bin_id = %s AND cleared_at IS NULL""",
                (row["collected_at"], collection_id, bin_id)).rowcount
        return dict(inserted=True, collection=row, alerts_cleared=cleared)

    #Commands and bin state (US-02, US-05, AC-11)

    def record_command(self, command_id, bin_id, actuator_type, command, requested_role, decision,
                       reason_code=None, source_event_id=None, run_id=None):
        """Record a command request and the backend's decision on it.

        Record denied commands too: the decision is evidence of role-limited
        control. Returns False if this command_id was already recorded.
        """
        with self._connection() as conn:
            result = conn.execute(
                """INSERT INTO actuator_commands
                   (command_id, run_id, bin_id, actuator_type, command, requested_role, decision, reason_code, source_event_id)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (command_id) DO NOTHING""",
                (command_id, run_id, bin_id, actuator_type, command, requested_role, decision, reason_code, source_event_id))
            return result.rowcount == 1

    def record_state_report(self, bin_id, actuator_type, reported_state,
                            command_id=None, effect_value=None, effect_unit=None, run_id=None):
        """Record what a device reported on its state topic.

        command_id links the report to the command it answers, so "command
        accepted" and "device reports on" stay separate but traceable.
        """
        with self._connection() as conn:
            return conn.execute(
                """INSERT INTO actuator_state_reports
                   (run_id, command_id, bin_id, actuator_type, reported_state, effect_value, effect_unit)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)
                   RETURNING report_id, run_id, command_id, bin_id, actuator_type, reported_state, effect_value, effect_unit, reported_at""",
                (run_id, command_id, bin_id, actuator_type, reported_state, effect_value, effect_unit)).fetchone()

    def command(self, command_id):
        """Return one command and every state report that answers it (AC-11 evidence)."""
        with self._connection() as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            command = conn.execute(
                "SELECT command_id, run_id, bin_id, actuator_type, command, requested_role, decision, reason_code, source_event_id, basis_event_ids, requested_at, state, reported_state, reported_at FROM actuator_commands WHERE command_id = %s",
                (command_id,)).fetchone()
            reports = conn.execute(
                "SELECT report_id, reported_state, effect_value, effect_unit, reported_at FROM actuator_state_reports WHERE command_id = %s ORDER BY reported_at, report_id",
                (command_id,)).fetchall()
        return dict(command=command, reports=reports)

    #Alerts (AC-03, AC-06, F-01)

    def raise_alert(self, bin_id, alert_type, source_event_id=None, run_id=None):
        """Open an alert. Returns False if the same alert is already open.

        The partial unique index ux_bin_alerts_one_open allows one open alert
        per bin and type, so a duplicate reading has no duplicate effect.
        """
        with self._connection() as conn:
            result = conn.execute(
                """INSERT INTO bin_alerts (run_id, bin_id, alert_type, source_event_id)
                   VALUES (%s, %s, %s, %s)
                   ON CONFLICT (bin_id, alert_type) WHERE cleared_at IS NULL DO NOTHING""",
                (run_id, bin_id, alert_type, source_event_id))
            return result.rowcount == 1

    def clear_alerts(self, bin_id, alert_type=None):
        """Close a bin's open alerts (all types, or one type). Returns how many."""
        with self._connection() as conn:
            if alert_type is None:
                result = conn.execute(
                    "UPDATE bin_alerts SET cleared_at = now() WHERE bin_id = %s AND cleared_at IS NULL", (bin_id,))
            else:
                result = conn.execute(
                    "UPDATE bin_alerts SET cleared_at = now() WHERE bin_id = %s AND alert_type = %s AND cleared_at IS NULL",
                    (bin_id, alert_type))
            return result.rowcount

    # Phone dashboard summary and collections (US-01, US-04)

    @staticmethod
    def _last_collection(conn, bin_id):
        return conn.execute(
            "SELECT " + S04_COLLECTION_COLUMNS + " FROM collection_records WHERE bin_id = %s"
            " ORDER BY collected_at DESC, collection_id DESC LIMIT 1", (bin_id,)).fetchone()

    def _newest_reading(self, conn, device_id, sensor_field):
        """Newest reading of one field. A collection resets the fill until a later reading arrives."""
        if sensor_field == "bin_weight":
            row = conn.execute(S04_WEIGHT_SQL, (device_id,)).fetchone()
        else:
            row = conn.execute(
                "SELECT " + S04_READING_COLUMNS + " FROM telemetry_events WHERE device_id = %s AND metric = %s"
                " ORDER BY observed_at DESC, event_id DESC LIMIT 1", (device_id, sensor_field)).fetchone()
        reading = self._s04_reading(row)
        if sensor_field != "fill_level":
            return reading
        collection = self._last_collection(conn, device_id)
        if collection is None or (reading is not None and reading["received_at"] > collection["collected_at"]):
            return reading
        return dict(event_id=collection["source_event_id"], device_id=device_id, sensor_field="fill_level",
                    value=collection["fill_after_pct"], unit="%", status="collected",
                    observed_at=collection["collected_at"], received_at=collection["collected_at"])

    @staticmethod
    def _lid_open_seconds(conn, bin_id, lid):
        """Seconds the lid has been open: the device's own figure or our receive times, whichever is longer."""
        if lid is None or lid["value"] != "open":
            return None
        return conn.execute(
            """SELECT GREATEST(
                   (SELECT EXTRACT(EPOCH FROM now() - min(received_at)) FROM telemetry_events
                    WHERE device_id = %(bin)s AND metric = 'lid_status' AND text_value = 'open'
                      AND received_at > COALESCE((SELECT max(received_at) FROM telemetry_events
                          WHERE device_id = %(bin)s AND metric = 'lid_status' AND text_value = 'closed'), '-infinity')),
                   (SELECT CASE WHEN jsonb_typeof(raw_event->'open_duration_s') = 'number'
                                THEN (raw_event->>'open_duration_s')::numeric END
                    FROM telemetry_events WHERE event_id = %(event)s)) AS seconds""",
            dict(bin=bin_id, event=lid["event_id"])).fetchone()["seconds"]

    def _bin_status(self, conn, thresholds):
        bin_id = thresholds["bin_id"]
        readings = {field: self._newest_reading(conn, bin_id, field) for field in S04_SENSOR_FIELDS}
        actuators = conn.execute(
            "SELECT actuator_type, reported_state, command_id, reported_at FROM bin_current_state WHERE bin_id = %s",
            (bin_id,)).fetchall()
        return dict(bin_id=bin_id, thresholds=thresholds, readings=readings,
                    lid_open_s=self._lid_open_seconds(conn, bin_id, readings["lid_status"]),
                    actuators={row["actuator_type"]: row for row in actuators},
                    last_collection=self._last_collection(conn, bin_id))

    def bin_statuses(self, bin_id=None):
        """Everything the phone view needs for every bin, or for one, from one snapshot."""
        where, args = ("", ()) if bin_id is None else (" WHERE bin_id = %s", (bin_id,))
        with self._connection() as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            bins = conn.execute(
                "SELECT bin_id, fill_trigger_pct, temp_trigger_c, safe_weight_kg, lid_close_after_s FROM bins"
                + where + " ORDER BY bin_id", args).fetchall()
            return [self._bin_status(conn, row) for row in bins]

    def bin_status(self, bin_id):
        """The same summary for one bin, or None if the bin is unknown."""
        return next(iter(self.bin_statuses(bin_id)), None)

    def collections(self, bin_id, limit):
        """Newest collection records, for one bin or all bins."""
        where, args = ("", ()) if bin_id is None else (" WHERE bin_id = %s", (bin_id,))
        with self._connection() as conn:
            return conn.execute(
                "SELECT " + S04_COLLECTION_COLUMNS + " FROM collection_records" + where
                + " ORDER BY collected_at DESC, collection_id DESC LIMIT %s", (*args, limit)).fetchall()

    # Backend contract (entities/telemetry_repository_port.py)
    # The functions below implement what the backend's BinCommandService and
    # TelemetryService call. Database errors are not caught here: they reach
    # the API's psycopg.Error handler, which answers 503 (AC-16, F-04).

    @staticmethod
    def _s04_reading(row):
        """Shape one telemetry row as the backend's S04 reading mapping."""
        if row is None:
            return None
        if row["numeric_value"] is not None:
            value = row["numeric_value"]
        elif row["text_value"] is not None:
            value = row["text_value"]
        else:
            value = row["boolean_value"]
        return dict(event_id=row["event_id"], device_id=row["device_id"], sensor_field=row["metric"],
                    value=value, unit=row["unit"], status=row["status"], observed_at=row["observed_at"],
                    received_at=row["received_at"])

    def get_reading(self, event_id):
        """One processed reading by its source event ID, or None (US-01, AC-01)."""
        with self._connection() as conn:
            row = conn.execute(
                "SELECT " + S04_READING_COLUMNS + " FROM telemetry_events WHERE event_id = %s",
                (str(event_id),)).fetchone()
        return self._s04_reading(row)

    def latest_bin_state(self, device_id, sensor_field=None):
        """Newest processed reading for a bin: of any field, or of one field only (US-01, US-02)."""
        with self._connection() as conn:
            if sensor_field is not None:
                return self._newest_reading(conn, device_id, sensor_field)
            row = conn.execute(
                "SELECT " + S04_READING_COLUMNS + " FROM telemetry_events WHERE device_id = %s"
                " ORDER BY observed_at DESC, event_id DESC LIMIT 1", (device_id,)).fetchone()
        return self._s04_reading(row)

    def create_command(self, command):
        """Persist one accepted command as 'pending' before it is published (US-02)."""
        actuator_type = ACTUATOR_FOR_COMMAND.get(command["command"])
        if actuator_type is None:
            raise ValueError("Unknown S04 command")
        basis = [str(event_id) for event_id in command.get("basis_event_ids", [])]
        with self._connection() as conn:
            conn.execute(
                """INSERT INTO actuator_commands
                   (command_id, run_id, bin_id, actuator_type, command, requested_role, decision,
                    source_event_id, basis_event_ids, requested_at, state)
                   VALUES (%s, %s, %s, %s, %s, %s, 'accepted', %s, %s, %s, %s)""",
                (str(command["command_id"]), command.get("run_id"), command["device_id"], actuator_type,
                 command["command"], command["requested_role"], basis[0] if basis else None, basis,
                 command["requested_at"], command.get("state", "pending")))

    def get_command(self, command_id):
        """One stored command by ID, or None (US-05)."""
        with self._connection() as conn:
            return conn.execute(
                """SELECT command_id, bin_id AS device_id, command, state, requested_at,
                          reported_state, reported_at, reason_code, run_id, requested_role, basis_event_ids
                   FROM actuator_commands WHERE command_id = %s""",
                (str(command_id),)).fetchone()

    def mark_command_reported(self, command_id, reported_state, reported_at, refused=False):
        """Record the device-reported state while the command is still pending (US-05, AC-11).

        The UPDATE only matches a pending command, so a duplicate report never
        overwrites the first. The same transaction adds the report to
        actuator_state_reports, so bin_current_state shows it. A device that
        refused the command is marked with reason_code 'device_refused'.
        Returns True if this report was recorded.
        """
        with self._connection() as conn:
            row = conn.execute(
                """UPDATE actuator_commands
                   SET state = 'observed', reported_state = %s, reported_at = %s, reason_code = %s
                   WHERE command_id = %s AND state = 'pending'
                   RETURNING run_id, bin_id, actuator_type""",
                (reported_state, reported_at, "device_refused" if refused else None, str(command_id))).fetchone()
            if row is None:
                return False
            conn.execute(
                """INSERT INTO actuator_state_reports
                   (run_id, command_id, bin_id, actuator_type, reported_state, reported_at)
                   VALUES (%s, %s, %s, %s, %s, %s)""",
                (row["run_id"], str(command_id), row["bin_id"], row["actuator_type"], reported_state, reported_at))
        return True

    def reset_run(self, run_id):
        """Delete one synthetic run's rows from every S04 table in ONE transaction.

        Returns the deleted row count per table, including zeros. Rows from
        other runs, bins, registrations and Lesson 11 tables are never touched.
        """
        deleted = {}
        with self._connection() as conn:
            for table in S04_RUN_TABLES:
                # Table names come from the fixed tuple above, never from input.
                deleted[table] = conn.execute(f"DELETE FROM {table} WHERE run_id = %s", (run_id,)).rowcount
        return deleted

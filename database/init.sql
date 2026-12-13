-- S04 Waste Management: core telemetry schema.
-- Runs once, when the postgres volume is empty (docker-entrypoint-initdb.d).

CREATE TABLE ingestion_trace_events (
    trace_event_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    trace_id       UUID NOT NULL,
    event_id       TEXT,
    run_id         TEXT,
    stage          TEXT NOT NULL
                   CHECK (stage IN (
                       'mqtt_received',
                       'message_validated',
                       'message_rejected',
                       'queue_enqueued',
                       'queue_enqueue_failed',
                       'raw_inserted',
                       'raw_duplicate',
                       'raw_write_failed',
                       'transform_started',
                       'transform_succeeded',
                       'transform_failed',
                       'database_write_started',
                       'database_inserted',
                       'database_duplicate',
                       'database_write_failed'
                   )),
    outcome        TEXT NOT NULL
                   CHECK (outcome IN (
                       'started',
                       'succeeded',
                       'rejected',
                       'duplicate',
                       'failed'
                   )),
    occurred_at    TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    device_id      TEXT,
    worker_name    TEXT,
    duration_ms    BIGINT CHECK (duration_ms IS NULL OR duration_ms >= 0),
    error_type     TEXT,
    error_message  TEXT,
    details        JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX ix_ingestion_trace_event_time
    ON ingestion_trace_events (event_id, occurred_at);

CREATE INDEX ix_ingestion_trace_id_time
    ON ingestion_trace_events (trace_id, occurred_at);

CREATE INDEX ix_ingestion_trace_run
    ON ingestion_trace_events (run_id, occurred_at);


-- Raw stage: the validated envelope exactly as received, before transform.
-- Written once per event ID; a second delivery hits the primary key (F-01).
CREATE TABLE raw_telemetry_events (
    event_id    TEXT PRIMARY KEY CHECK (length(btrim(event_id)) > 0),
    run_id      TEXT,
    device_id   TEXT NOT NULL,
    received_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    raw_event   JSONB NOT NULL,
    CHECK (raw_event->>'event_id' = event_id)
);

CREATE INDEX ix_raw_telemetry_run
    ON raw_telemetry_events (run_id, received_at);


-- Processed (typed) stage. No foreign key to the raw table: the supplied
-- tests insert typed rows directly, and F-02 needs the two stages independent.
CREATE TABLE telemetry_events (
    event_id      TEXT PRIMARY KEY CHECK (length(btrim(event_id)) > 0),
    run_id        TEXT,
    device_id     TEXT NOT NULL,
    metric        TEXT NOT NULL
                  CHECK (metric IN (
                      'temperature', 'pm25', 'smoke', 'leak',
                      'fill_level', 'bin_temperature', 'bin_weight', 'lid_status'
                  )),
    observed_at   TIMESTAMPTZ NOT NULL,
    received_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    numeric_value NUMERIC,
    boolean_value BOOLEAN,
    text_value    TEXT,
    unit          TEXT,
    -- A typed row exists only for an accepted reading; the fixtures and the
    -- read API show this status next to the value (AC-01..AC-09).
    status        TEXT NOT NULL DEFAULT 'accepted' CHECK (status = 'accepted'),
    raw_event     JSONB NOT NULL,

    -- Each metric stores its value in exactly one typed column.
    CHECK (
        (
            metric IN ('temperature', 'pm25', 'fill_level', 'bin_temperature', 'bin_weight')
            AND numeric_value IS NOT NULL
            AND boolean_value IS NULL
            AND text_value IS NULL
        )
        OR
        (
            metric IN ('smoke', 'leak')
            AND numeric_value IS NULL
            AND boolean_value IS NOT NULL
            AND text_value IS NULL
        )
        OR
        (
            metric = 'lid_status'
            AND numeric_value IS NULL
            AND boolean_value IS NULL
            AND text_value IN ('open', 'closed')
        )
    ),
    -- Physical limits: a bin cannot be more than full or weigh less than nothing.
    CHECK (metric <> 'fill_level' OR numeric_value BETWEEN 0 AND 100),
    CHECK (metric <> 'bin_weight' OR numeric_value >= 0)
);

CREATE INDEX ix_telemetry_device_metric_time
    ON telemetry_events (device_id, metric, observed_at DESC);

CREATE INDEX ix_telemetry_run
    ON telemetry_events (run_id, observed_at);

CREATE TABLE IF NOT EXISTS device_registrations (
    device_id TEXT PRIMARY KEY,
    registered_at TIMESTAMPTZ NOT NULL DEFAULT now()
);



-- One row per bin, with the thresholds from fixtures/scenario-cases.yml.
-- Storing them here gives the rule code one source of truth instead of
-- numbers copied into ingestion, backend and frontend.
CREATE TABLE IF NOT EXISTS bins (
    bin_id            TEXT PRIMARY KEY CHECK (bin_id ~ '^BIN-[0-9]{2,}$'),
    fill_trigger_pct  NUMERIC NOT NULL DEFAULT 85  CHECK (fill_trigger_pct BETWEEN 0 AND 100),   -- S04-B01, G01
    temp_trigger_c    NUMERIC NOT NULL DEFAULT 60,                                                -- S04-B02, G02 (strictly above)
    safe_weight_kg    NUMERIC NOT NULL DEFAULT 100 CHECK (safe_weight_kg > 0),                    -- S04-B03, G03 (at least)
    lid_close_after_s INTEGER NOT NULL DEFAULT 30  CHECK (lid_close_after_s > 0)                  -- S04-B04, G04
);

INSERT INTO bins (bin_id) VALUES ('BIN-01'), ('BIN-02') ON CONFLICT DO NOTHING;


-- A command request, the backend's decision and the device-reported result
-- (US-02, US-05, AC-11). The backend records an accepted command as
-- 'pending' before publishing it; the first state report for that
-- command_id moves it to 'observed'. 'timed_out' is never stored: the
-- backend derives it from requested_at. Every report is also kept in
-- actuator_state_reports as history.
CREATE TABLE IF NOT EXISTS actuator_commands (
    command_id      TEXT PRIMARY KEY CHECK (length(btrim(command_id)) > 0),
    run_id          TEXT,
    bin_id          TEXT NOT NULL REFERENCES bins(bin_id),
    actuator_type   TEXT NOT NULL CHECK (actuator_type IN ('compactor', 'warning_alarm', 'bin_lock', 'lid_motor')),
    command         TEXT NOT NULL,
    requested_role  TEXT NOT NULL CHECK (requested_role IN ('viewer', 'operator', 'rule')),
    decision        TEXT NOT NULL DEFAULT 'accepted' CHECK (decision IN ('accepted', 'denied', 'publish_failed')),
    reason_code     TEXT,
    source_event_id TEXT,              -- telemetry event that prompted the command, if any
    basis_event_ids TEXT[] NOT NULL DEFAULT '{}',  -- readings that satisfied the safety rule (US-02)
    requested_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    state           TEXT NOT NULL DEFAULT 'pending' CHECK (state IN ('pending', 'observed')),
    reported_state  TEXT,
    reported_at     TIMESTAMPTZ,

    -- 'observed' always has a reported state and time; 'pending' never does.
    CHECK ((state = 'observed') = (reported_state IS NOT NULL AND reported_at IS NOT NULL)),

    -- Each actuator accepts only its own command (S04-B01..B04).
    CHECK (
        (actuator_type = 'compactor'     AND command = 'compact') OR
        (actuator_type = 'warning_alarm' AND command IN ('activate alarm', 'clear alarm')) OR
        (actuator_type = 'bin_lock'      AND command IN ('lock deposits', 'unlock deposits')) OR
        (actuator_type = 'lid_motor'     AND command = 'close lid')
    )
);

CREATE INDEX IF NOT EXISTS ix_actuator_commands_bin_time
    ON actuator_commands (bin_id, requested_at DESC);


-- What the device reported back over the state topic.
-- command_id is NULL for reports without a command (e.g. a status snapshot).
CREATE TABLE IF NOT EXISTS actuator_state_reports (
    report_id      BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id         TEXT,
    command_id     TEXT REFERENCES actuator_commands(command_id) ON DELETE SET NULL,
    bin_id         TEXT NOT NULL REFERENCES bins(bin_id),
    actuator_type  TEXT NOT NULL CHECK (actuator_type IN ('compactor', 'warning_alarm', 'bin_lock', 'lid_motor')),
    reported_state TEXT NOT NULL,
    effect_value   NUMERIC,            -- e.g. 65 after compaction
    effect_unit    TEXT,               -- e.g. '%'
    reported_at    TIMESTAMPTZ NOT NULL DEFAULT now(),

    -- Same rule the backend applies to device reports (entities/bin_command.py).
    CHECK (reported_state ~ '^[a-z][a-z0-9 _-]{0,31}$')
);

CREATE INDEX IF NOT EXISTS ix_state_reports_bin_actuator_time
    ON actuator_state_reports (bin_id, actuator_type, reported_at DESC);


-- A collection visit (US-04, AC-10, S04-G05).
CREATE TABLE IF NOT EXISTS collection_records (
    collection_id   TEXT PRIMARY KEY CHECK (collection_id ~ '^COL-[0-9]{2,}$'),
    run_id          TEXT,
    bin_id          TEXT NOT NULL REFERENCES bins(bin_id),
    collected_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    fill_before_pct NUMERIC CHECK (fill_before_pct BETWEEN 0 AND 100),
    fill_after_pct  NUMERIC NOT NULL DEFAULT 0 CHECK (fill_after_pct BETWEEN 0 AND 100),
    source_event_id TEXT
);

CREATE INDEX IF NOT EXISTS ix_collection_bin_time
    ON collection_records (bin_id, collected_at DESC);


-- Full, hot, heavy and lid-open alerts. An alert stays open until a
-- collection (or the next normal reading) clears it.
CREATE TABLE IF NOT EXISTS bin_alerts (
    alert_id                 BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id                   TEXT,
    bin_id                   TEXT NOT NULL REFERENCES bins(bin_id),
    alert_type               TEXT NOT NULL CHECK (alert_type IN ('full', 'hot', 'heavy', 'lid_open')),
    source_event_id          TEXT REFERENCES telemetry_events(event_id) ON DELETE SET NULL,
    raised_at                TIMESTAMPTZ NOT NULL DEFAULT now(),
    cleared_at               TIMESTAMPTZ,
    cleared_by_collection_id TEXT REFERENCES collection_records(collection_id) ON DELETE SET NULL,
    CHECK (cleared_at IS NULL OR cleared_at >= raised_at)
);

-- At most one open alert per bin and type, so a duplicate reading cannot
-- raise a second alert (F-01: "duplicate recorded without duplicate effect").
CREATE UNIQUE INDEX IF NOT EXISTS ux_bin_alerts_one_open
    ON bin_alerts (bin_id, alert_type) WHERE cleared_at IS NULL;


-- Latest value of each metric for each bin, for the phone dashboard (US-01).
-- The backend can SELECT from this instead of repeating the DISTINCT ON query.
CREATE OR REPLACE VIEW bin_latest_readings AS
SELECT DISTINCT ON (t.device_id, t.metric)
       t.device_id AS bin_id,
       t.metric,
       t.event_id,
       t.observed_at,
       t.numeric_value,
       t.text_value,
       t.unit
FROM telemetry_events t
JOIN bins b ON b.bin_id = t.device_id
ORDER BY t.device_id, t.metric, t.observed_at DESC, t.event_id DESC;


-- Current state of every actuator on every bin: the newest report for each.
-- A view (not a table) so it can never disagree with the report history,
-- and it survives restarts because the reports are stored.
CREATE OR REPLACE VIEW bin_current_state AS
SELECT DISTINCT ON (r.bin_id, r.actuator_type)
       r.bin_id,
       r.actuator_type,
       r.reported_state,
       r.effect_value,
       r.effect_unit,
       r.command_id,
       r.run_id,
       r.reported_at
FROM actuator_state_reports r
ORDER BY r.bin_id, r.actuator_type, r.reported_at DESC, r.report_id DESC;
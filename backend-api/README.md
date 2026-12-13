# Lesson 11 backend API

FastAPI serves the APIs on internal port `8000`; Compose publishes it at <http://localhost:18000/> by default. Nginx serves the dashboard at <http://localhost:18080/> and proxies `/api/` requests to FastAPI. API docs are `/api/doc`, OpenAPI JSON is `/api/openapi.json`. Compose sets `DATABASE_URL` and `PUBLIC_MQTT_HOST`/`PUBLIC_MQTT_PORT`. The application upgrades registration and personal-access schemas before readiness. The additive migration supports fresh and existing Lesson 11 databases, preserves telemetry/registrations, and seeds synthetic actors once without restoring grants removed later. Do not delete the volume to upgrade.

## Seven topic connections

The service stack demonstrates ingestion (Gateway to ingestion to PostgreSQL), validation (device payload and protected request checks), error handling (safe protected responses; ingestion write failures traced without retry/replay), event logging (pipeline traces separated from metadata-only access audits), telemetry storage (typed/raw events and deduplication preserved), personal access (actor-scoped reads), and sensitive access (a separate read requiring an additional grant).

## Existing registration, actuator and telemetry APIs

The registration table starts empty. `GET /api/v1/devices/catalogue` provides supported IDs and capabilities; it is an allow-list, not authentication. Register through the browser's **Device registration** form, which posts to `POST /api/v1/registrations`. Other service interfaces include `GET /api/v1/registrations`, `GET /api/v1/registrations/snapshot`, and `POST /api/v1/gateway/activation`. Do not use CLI or source edits to register devices.

`GET /api/v1/actuators` reports command and observed status. `POST /api/v1/actuators/{device_id}/commands` accepts `{"command":"set_power","value":true}` or `false` for a registered actuator. A `202` indicates publication accepted, not application; use observed status/freshness. Actuators report every five seconds; status is stale after fifteen seconds or disconnection, and commands time out after ten seconds without a matching report. Environment feedback retries every two seconds with a two-second timeout. There are no automatic control rules.

Telemetry remains read-only at `/api/v1/telemetry` and `/api/v1/telemetry/latest`; `/api/v1/traces` exposes ingestion traces and `/api/v1/health` reports health. All three telemetry and trace reads accept S04 values too: for example `/api/v1/traces?event_id=s04-trace-01` or `/api/v1/telemetry?metric=fill_level&start=2026-11-25T00:00:00Z`. Telemetry history covers only the last five minutes unless `start` is given, so fixtures with fixed timestamps need it. Existing synthetic telemetry, traces, registration and control APIs remain public in this local demo and do not join personal records or expose access audits. Existing ingestion database failures are traced and not retried/replayed.

## Personal and sensitive records

Protected endpoints require `Authorization: Bearer <demo-credential>`:

- `GET /api/v1/personal-records?limit=20&offset=0`
- `GET /api/v1/personal-records/{person_id}`
- `GET /api/v1/personal-records/{person_id}/sensitive`

List bounds are limit 1–100 and offset 0–10000. UUIDs and query keys are validated. The backend resolves a fixed credential to a seeded actor; caller-supplied person, role or permission values never grant access. SQL binds actor/person/home scope for both list and item reads. Sensitive data is queried separately and requires the same scope plus an explicit stored grant. Responses use explicit DTOs; ordinary personal results omit the sensitive field entirely. Unknown and out-of-scope UUIDs return the same 404 envelope. Missing/invalid credentials return 401; invalid requests 400; database/dependency or required-audit failure 503. Errors do not expose SQL, request fragments or exception text. Protected responses include `Cache-Control: no-store` and a server-generated `X-Correlation-ID`.

The fictional fixture matrix is in the parent README. A1 (`lesson11-peter-granted`) reads Peter Parker's ordinary and sensitive records; A2 (`lesson11-peter-basic`) reads the same ordinary record but is denied the sensitive note; A3 (`lesson11-bruce-granted`) reads Bruce Wayne's records. These fixed credentials are public teaching values: anyone can impersonate the corresponding fixture actor. They are not production authentication. Fixture names and invented accommodation notes are not real personal data.

Each protected decision requires one committed audit write before a response releases data. Audit rows contain actor when resolved, action, opaque resource ID, decision/reason, UTC time and correlation ID, but not names, home details, note contents, credentials, bodies or raw exceptions. Audit failure fails closed with 503, including when a scoped query already returned data. The API has no audit-read route. Browser matrix and direct request examples are in the parent README.

## S04 bin commands (US-02)

`POST /api/v1/s04/bins/{device_id}/commands` with body `{"command": "compact"}` asks a synthetic bin to act. The four commands are `compact`, `activate alarm`, `lock deposits` and `close lid` (the fixture names, spaces included). The endpoint requires `Authorization: Bearer <demo-credential>`, and the role is resolved on the server from the credential's SHA-256 digest. A role or other field in the request body never grants access.

| Synthetic credential | Role | Result |
| --- | --- | --- |
| `s04-demo-operator` | operator | may issue commands |
| `s04-demo-viewer` | viewer | 403 `forbidden` |

These are public teaching values for synthetic bins, not production authentication. They identify a role, not a person.

The server checks the latest processed reading for each field the rule needs (`latest_bin_state(device_id, sensor_field)`) before accepting:

| Command | Rule (all readings received at most 60 s ago, expected unit) |
| --- | --- |
| `compact` | `fill_level` ≥ 85 % and `bin_weight` < 100 kg |
| `activate alarm` | `bin_temperature` > 60 deg C |
| `lock deposits` | `bin_weight` ≥ 100 kg |
| `close lid` | `lid_status` is `open` |

The newest reading is chosen by its device time (`observed_at`), but its age counts from when the server stored it (`received_at`). This lets the supplied fixtures, which carry fixed timestamps, trigger their commands. The trade-off is that a reading delivered late still counts as fresh when no newer one exists. A reading dated more than 5 s in the future is refused. When a `fill_level` event also carries `weight_kg`, as S04-X01 does, that weight is used unless a newer `bin_weight` reading exists. After a collection, the fill level counts as 0 % until the next reading arrives.

Responses: `202 {"command_id": "<uuid>", "state": "pending"}` once the command is recorded (`create_command`) and the broker acknowledges it. `400` is returned for an unknown command or body, `401` for a missing or invalid credential (with `WWW-Authenticate: Bearer`) and `403` when the caller is not an operator. `409` means `rule_not_met`, `stale_reading` or `no_reading`. `503` covers a database failure or an unacknowledged publication. A 202 means the command was accepted, not that it took effect: the bin reports its effect separately on the state topic, carrying the same `command_id` (see US-05 below).

The command is published as QoS 1 UTF-8 JSON `{"event_id": "<command_id>", "run_id", "device_id", "command"}` to `128-354/s04/{run_id}/command/{device_id}` with client ID `s04-{run_id}-backend`. Settings:

| Variable | Default | Assessed run |
| --- | --- | --- |
| `S04_MQTT_HOST` | `public-broker` (local Compose broker) | `test.mosquitto.org` |
| `S04_MQTT_PORT` | `1883` | `1883` |
| `S04_RUN_ID` | `synthetic-run-01` | a fresh synthetic ID per run (letters, digits, `_`, `-`) |

Example (S04-X22) against the local stack:

```sh
curl -i -X POST http://localhost:18000/api/v1/s04/bins/BIN-01/commands \
  -H 'Authorization: Bearer s04-demo-operator' -H 'Content-Type: application/json' \
  -d '{"command": "compact"}'
```

## S04 reported command state (US-05)

The backend uses the same S04 MQTT connection and settings to subscribe to `128-354/s04/{run_id}/state/+` at QoS 1. Each bin reports a command's result as UTF-8 JSON on `128-354/s04/{run_id}/state/{device_id}`:

```json
{"event_id": "s04-state-01", "run_id": "synthetic-run-01", "device_id": "BIN-01",
 "command_id": "<command_id from the 202>", "reported_state": "on",
 "effect": {"sensor_field": "fill_level", "from": 90, "to": 65, "unit": "%"}}
```

`command_id`, `device_id` (must equal the topic's bin) and `reported_state` (lower-case, such as `on`, `locked` or `closed`) are required. `success` is optional: `false` means the bin refused the command, and the backend stores the reason code `device_refused`. Other fields are accepted but not stored. The backend records the report with `mark_command_reported(command_id, reported_state, reported_at)`, using its own receive time as `reported_at`. It ignores these reports, logging each without stopping the subscription:

- malformed or non-UTF-8 JSON, and missing or invalid fields
- retained messages
- an unknown command ID, or another bin's command
- a command that is already observed
- a report arriving 10 s or more after `requested_at`

`GET /api/v1/s04/bins/{device_id}/commands/{command_id}` returns `command_id`, `command`, `state`, `reported_state` and `reported_at`. `state` is `observed` once a report is recorded, `refused` when that report had `success: false`, `timed_out` when no report arrived within 10 s of `requested_at`, and `pending` otherwise. The timeout is worked out when the command is read and is never stored. `reported_state` and `reported_at` are `null` unless the state is `observed` or `refused`. An unknown command ID, or a command belonging to another bin, returns `404 not_found`. A malformed command ID returns `400` and a database failure `503`. Like the other telemetry reads, this endpoint needs no credential.

The updated process value (fill level 65 %) reaches SQL and the browser as ordinary telemetry with its own event ID. The `effect` field in the report is not the source of truth.

## S04 bin overview, alerts and collections (US-01, US-04)

| Endpoint | Returns |
| --- | --- |
| `GET /api/v1/s04/bins` | every bin: newest readings, thresholds, reported actuator states, open alerts, last collection |
| `GET /api/v1/s04/bins/{device_id}` | the same for one bin, or `404 not_found` |
| `GET /api/v1/s04/alerts` | open alerts of every bin |
| `GET /api/v1/s04/collections?device_id=BIN-01&limit=50` | recorded collections, newest first (limit 1–100) |
| `POST /api/v1/s04/bins/{device_id}/collections` | records a collection (operator only) |

Each reading keeps its source `event_id`. A sensor that has not reported is `null`.

Alerts are worked out from the newest readings and the bin's thresholds when they are read. They are not stored, so a duplicate event cannot raise a second alert and the `bin_alerts` table stays empty.

| Alert | Raised when |
| --- | --- |
| `full` | fill level ≥ 85 % |
| `hot` | temperature > 60 deg C |
| `heavy` | weight ≥ 100 kg |
| `lid_open` | lid open for 30 s or longer, from the device's `open_duration_s` or the receive times |

Recording a collection resets the fill level to 0 % and clears the bin's alerts until a later reading arrives. The original readings stay in SQL unchanged. The body takes a synthetic `collection_id` (`COL-` and at least two digits) and an optional `source_event_id`; the server supplies the fill before collection. No worker or household identity is accepted.

```sh
curl -i -X POST http://localhost:18000/api/v1/s04/bins/BIN-01/collections \
  -H 'Authorization: Bearer s04-demo-operator' -H 'Content-Type: application/json' \
  -d '{"collection_id": "COL-01", "source_event_id": "s04-rule-09"}'
```

A new collection returns `201` with the record and `alerts_cleared`. A repeated `collection_id` returns `409 duplicate_collection` and changes nothing. Other errors match the S04 commands: `400`, `401`, `403`, `404` and `503`.

## S04 run-scoped reset

`POST /api/v1/s04/runs/{run_id}/reset` deletes the S04 rows of one synthetic run and nothing else. Other runs and Lesson 11 data are kept. The endpoint uses the same rules as the S04 commands:

- **Credentials:** `Authorization: Bearer s04-demo-operator` is required. A missing or invalid credential returns `401` with `WWW-Authenticate: Bearer`, and `s04-demo-viewer` returns `403 forbidden`. Credentials are checked before `run_id`.
- **`run_id`:** 1–64 letters, digits, `-` or `_`. Anything else returns `400 invalid_request`, and nothing is deleted.
- **Deletion:** the backend calls the repository's `reset_run(run_id)` with exactly the `run_id` from the path. That function deletes the run's rows from every S04 table in one transaction.
- **Database failure:** returns the usual safe `503 service_unavailable`.

Reset the synthetic run against the local stack:

```sh
curl -i -X POST http://localhost:18000/api/v1/s04/runs/synthetic-run-01/reset \
  -H 'Authorization: Bearer s04-demo-operator'
```

A successful reset returns `200` with the deleted row count per table, for example:

```json
{"run_id": "synthetic-run-01", "deleted": {
  "bin_alerts": 0, "actuator_state_reports": 1, "actuator_commands": 1, "collection_records": 0,
  "telemetry_events": 3, "raw_telemetry_events": 3, "ingestion_trace_events": 9}}
```

The table names and counts come from `reset_run`. A second reset of the same run returns zero counts. Before re-running a fixture, run the read-only raw and SQL event-ID queries to check that the run's event IDs are absent. For the assessed run, replace `synthetic-run-01` with that run's fresh ID.

## S04 tests

`python -m unittest discover -s tests` uses fake repositories and needs no database. To check the same code against real PostgreSQL, start a throwaway database and follow the commands at the top of `tests/test_s04_repository_integration.py`. Each test creates its own schema from `database/init.sql` and drops it afterwards.

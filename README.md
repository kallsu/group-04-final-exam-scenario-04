# Scenario S04 · Waste Management

Draft for Academic Affairs. Follow the assessment instructions published by the Course Leader for the actual submission and controlled exam.

The source baseline is the IoT Lesson 11 practical at course repository commit `c12a023caf30fb917d59215850617c53470d53b1`. It supplies simulated devices, Gateway, ingestion, PostgreSQL, FastAPI and the web dashboard. The added files support Scenario S04 evidence and CI, and the optional broker overlay changes only the application-side MQTT connection and topic namespace. The [scenario](SCENARIO.md) identifies the prototype work.

## Start the stack

Run from this repository root. Use Docker with Compose v2, Python 3.12 and Node 22 for the supplied checks. The [Compose file](compose.yaml) builds the [simulator](Dockerfile), [API](backend-api/Dockerfile), [ingestion](ingestion/Dockerfile) and [frontend](frontend-web/Dockerfile). It starts the Gateway, simulator, local broker, PostgreSQL and web/API services. Published MQTT, API and web endpoints bind to loopback by default. [Group settings](group.yml) record the defaults and the [workflow guide](GITHUB-ACTIONS.md) gives the test commands. Keep the settings and documented commands aligned when customising the interface.

```sh
docker compose up --build --wait
docker compose ps
docker compose exec postgres pg_isready -U telemetry -d telemetry
docker compose exec public-broker mosquitto_pub -h localhost -t healthcheck -m ok
```

Open [the API readiness endpoint](http://127.0.0.1:18000/api/v1/health) and [the dashboard](http://127.0.0.1:18080/).

If startup fails, check `docker compose ps` and `docker compose logs gateway ingestion postgres backend`. Check the port mappings and use the browser's API requests to distinguish an empty history from a failed read. Restart with `docker compose down` followed by the startup command. This retains SQL data. For a disposable test, start with `docker compose -p s04-replay up --build --wait` and finish with `docker compose -p s04-replay down --volumes`. This erases that test project's database.

## Seed synthetic data

These instructions exercise the Lesson 11 baseline.

PostgreSQL init and backend startup apply the [migrations](database/). The Waste Management dashboard has no registration form, so register `t1` and `ac1` with `POST /api/v1/registrations` and the body `{"device_id": "t1"}`, for example on the [OpenAPI page](http://127.0.0.1:18000/api/doc). Wait for Gateway activation and temperature history.

To test ingestion at the Gateway output boundary, publish [the baseline temperature fixture](fixtures/baseline-temperature.json) using a fresh event UUID and current Unix timestamp in a temporary copy. On Linux or macOS a local MQTT client can publish using the following command. On Windows use the same client options with PowerShell syntax.

```sh
mosquitto_pub -h 127.0.0.1 -p 11883 -q 1 -t my-house/gw/out -f reading.json
```

## Inspect readings and actuator state

Use the dashboard ON/OFF controls to check the reported actuator state, freshness and Environment feedback. The [OpenAPI page](http://127.0.0.1:18000/api/doc) documents registration and actuator endpoints. Use `GET /api/v1/actuators` to inspect status and `POST /api/v1/actuators/ac1/commands` with `{"command":"set_power","value":true}` to send the baseline command.

```sh
docker compose exec postgres psql -U telemetry -d telemetry
```

In the SQL client, substitute the emitted UUID for the example UUID in both queries.

```sql
SELECT event_id, raw_event FROM telemetry_events
WHERE event_id = 'b57c2762-e14a-40c5-96b1-7dc765304841';
SELECT event_id, metric, numeric_value, unit, observed_at FROM telemetry_events
WHERE event_id = 'b57c2762-e14a-40c5-96b1-7dc765304841';
```

The baseline stores the raw JSON envelope and transformed fields on the same PostgreSQL row. Read history at `GET /api/v1/telemetry?device_id=synthetic-probe` and traces at `GET /api/v1/traces?event_id=<UUID>`. Refresh the dashboard and inspect the temperature history. The default history window is five minutes. To observe the end-to-end device path, register `t1` and use its Gateway-generated event ID from the history endpoint instead of injecting directly at the output.

## External MQTT baseline test

Use the provided [external overlay](compose.external.yaml) in a disposable project with simulated devices and synthetic readings. Use a fresh unpredictable alphanumeric run ID for each attempt. The Gateway, ingestion and control publisher use unique run-prefixed client IDs, broker `test.mosquitto.org:1883` and QoS 1. The application input and output are `iot-class/<run-id>/gw/in` and `iot-class/<run-id>/gw/out`. Keep credentials, protected data and physical equipment off the public broker. The public connection is a test transport.

Stop the default stack to free the ports. Run these POSIX shell commands, or set `$env:IOT_RUN_ID` to a random value in PowerShell and use the equivalent environment variable expansion.

```sh
export IOT_RUN_ID="$(python -c 'import uuid; print(uuid.uuid4().hex)')"
docker compose -p s04-external -f compose.yaml -f compose.external.yaml up --build --wait
mosquitto_sub -h test.mosquitto.org -p 1883 -i "observe-${IOT_RUN_ID}" -q 1 -t "iot-class/${IOT_RUN_ID}/gw/out" -v
```

With the independent subscriber running, register `t1` and wait for its telemetry envelope. Match an observed UUID to the raw JSON, typed SQL and dashboard API results using the queries above. In a second terminal, a direct ingestion probe can publish a fresh fixture with `mosquitto_pub -h test.mosquitto.org -p 1883 -i "inject-${IOT_RUN_ID}" -q 1 -t "iot-class/${IOT_RUN_ID}/gw/out" -f reading.json`. Identify which observations came from the Gateway and which came from the injector. Record broker, topic, UUID, raw/SQL/UI results and limitations in group-answer YAML. Stop the independent subscriber and run `docker compose -p s04-external -f compose.yaml -f compose.external.yaml down --volumes` at the end of this disposable test. The local CI run uses the local broker.

## Waste Management transport

For the assessed prototype, adapt the application-side transport to `test.mosquitto.org:1883` with QoS 1 and UTF-8 JSON. Set a fresh synthetic run ID and use `128-354/s04/{run_id}/telemetry/{device_id}`, `128-354/s04/{run_id}/command/{device_id}` and `128-354/s04/{run_id}/state/{device_id}`. Assign each participant a distinct `s04-{run_id}-{role}` client ID. Use the observer role to subscribe independently to the scoped topics and record topic, timestamp, payload and event ID. The external baseline above continues to use its `iot-class/<run-id>/gw/out` topic.

Document the prototype injection, raw and processed lookups, 390 px browser view, authorised command, separate reported state referencing the command ID, and run-scoped reset. Use the [synthetic cases](fixtures/scenario-cases.yml) and preserve the observables when adapting the baseline.

### Run the bins on the local broker

The simulator and the fixture injector use port 18884 with `--local`, so start the stack with that MQTT port. Python needs the packages in [requirements.txt](requirements.txt). A database volume created before the S04 tables were added does not have them, so use a new project name as below.

```sh
python -m pip install -r requirements.txt
LESSON11_MQTT_PORT=18884 docker compose -p s04-demo up -d --build --wait
python -m tools.bin_simulator --local --run-id synthetic-run-01 --scenario full
```

In PowerShell, run `$env:LESSON11_MQTT_PORT="18884"` first, then the Compose command without the prefix. Use a new terminal for the test commands, because they expect the default port.

The simulator publishes BIN-01 and BIN-02 every five seconds until Ctrl+C. The scenarios are `normal`, `full`, `hot`, `heavy` and `open`. With `open`, the lid closes by itself after 30 s.

### Publish a fixture and follow it

The fixtures carry fixed timestamps from 25 November 2026, so simulator readings count as newer. To see a fixture as the latest bin reading, publish it on a fresh or reset run before starting the simulator. Looking it up by event ID works at any time.

```sh
python -m tools.fixture_injector S04-X20 --local --run-id synthetic-run-01
curl http://127.0.0.1:18000/api/v1/s04/events/s04-trace-01
docker compose -p s04-demo exec postgres psql -U telemetry -d telemetry -c "SELECT raw_event FROM raw_telemetry_events WHERE event_id = 's04-trace-01'" -c "SELECT event_id, metric, numeric_value, unit, status FROM telemetry_events WHERE event_id = 's04-trace-01'"
```

The API and the typed row show `90` and `%` with the same event ID. The [traces page](http://127.0.0.1:18080/traces.html) lists each stage for that event ID.

To watch the messages from a separate client, run this before publishing:

```sh
docker compose -p s04-demo exec public-broker mosquitto_sub -q 1 -v -t '128-354/s04/synthetic-run-01/#'
```

### Send a command and read the reported state

Keep the simulator running with the matching scenario. The commands are `compact` (`full`), `activate alarm` (`hot`), `lock deposits` (`heavy`) and `close lid` (`open`). The credential is a public teaching value.

```sh
curl -X POST http://127.0.0.1:18000/api/v1/s04/bins/BIN-01/commands -H 'Authorization: Bearer s04-demo-operator' -H 'Content-Type: application/json' -d '{"command": "compact"}'
curl http://127.0.0.1:18000/api/v1/s04/bins/BIN-01/commands/<command_id>
curl http://127.0.0.1:18000/api/v1/s04/bins
```

The first call returns a `command_id`. The second shows `observed` with the reported state once the bin answers, or `timed_out` after 10 s. The [API guide](backend-api/README.md) covers roles, safety limits, alerts and collections.

### Reset one run

Stop the simulator, then clear only this run. The last command removes the demo stack and its database.

```sh
curl -X POST http://127.0.0.1:18000/api/v1/s04/runs/synthetic-run-01/reset -H 'Authorization: Bearer s04-demo-operator'
docker compose -p s04-demo down --volumes
```

### Use the external broker

Without `--local`, the simulator and the injector connect to `test.mosquitto.org:1883`. Give the stack the same broker and a fresh run ID. Send only synthetic data.

```sh
export S04_RUN_ID="$(python -c 'import uuid; print(uuid.uuid4().hex)')"
S04_MQTT_HOST=test.mosquitto.org docker compose -p s04-public up -d --build --wait
python -m tools.fixture_injector S04-X20 --run-id "$S04_RUN_ID"
python -m tools.bin_simulator --run-id "$S04_RUN_ID" --scenario full
```

Stop the simulator with Ctrl+C and run `docker compose -p s04-public down --volumes` at the end. [Two recorded runs](tests/observations/public-broker.yml) show the expected results.

## Project materials

- [Simulator configuration](configurations/) and source for [devices](devices/), [sensors](sensors/), [actuators](actuators/), [Environment](environment/), [Gateway](gateway/), [ingestion](ingestion/), [API](backend-api/) and [dashboard](frontend-web/)

- [Student guide](STUDENT-GUIDE.md), [scenario stories](SCENARIO.md), [synthetic cases](fixtures/scenario-cases.yml) and [rubric](RUBRIC.md)
- [AI evidence guide](AI-EVIDENCE.md) and [YAML schemas and examples](template/)
- [GitHub Actions guide](GITHUB-ACTIONS.md), [PR workflow](.github/workflows/check-project.yml) and [merge workflow](.github/workflows/build-submission.yml)
- [Device dependencies](requirements.txt), [API dependencies](backend-api/requirements.txt), [ingestion dependencies](ingestion/requirements.txt), [CI dependencies](requirements-ci.txt) and [baseline tests](tests/)
- [Student validation](tools/validate.py) and [build, runtime and ZIP command](tools/project.py). The merge generates `evidence/run.yml`, `evidence/runtime.yml` and `evidence/tests.yml`.

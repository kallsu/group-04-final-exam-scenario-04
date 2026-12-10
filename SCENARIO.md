# S04 · Waste Management

Monitor synthetic bins and plan collections Overflow and unnecessary scheduled journeys need visible, timely decisions. Prioritised collection and deterministic overflow prevention.

The [Lesson 11 starter](README.md#start-the-stack) is the baseline. Lesson 11 starter simulates connected-home sensors, manual AC/fan commands, SQL telemetry and browser views. Extend its pattern to a reusable bin model with fill, temperature, weight and lid controls, timed closure, alerts and collection records; no physical compactor or route service is required. Implement the assessed behaviour as student work.

Use synthetic bin and collection IDs without household or worker identities; role-limit controls and retain only needed collection history.

Use US and AC codes in issues; cite case, requirement and fixture IDs from the [fixture matrix](fixtures/scenario-cases.yml). Record event IDs, expected and observed results and broker, raw, SQL, browser and log evidence.

## US-01 — Read current conditions from a phone

As a waste collection officer, I want to see the latest readings on my phone so that I can decide where to act first.

Trace `S04-C20` · `S04-R20` · `S04-X20`.

```gherkin
Scenario: AC-01 S04-C20
  Given Scoped external broker and clean local SQL.
  When Publish the fixed event and inspect the independent MQTT observation, raw row and SQL row.
  And Reload the dashboard in a named smartphone profile with a 390 px-wide portrait viewport.
  Then One raw and one SQL row with source event ID s04-trace-01 and processed 90 %; phone browser shows the same ID, value and unit.
```

The dashboard must adapt to the smartphone viewport. The operator must be able to find BIN-01 and read the labels, event ID `s04-trace-01`, value `90 %` and status without zooming or horizontal page scrolling. Text and controls must remain free of clipping and overlap.

In the same phone viewport, use the dashboard to activate the hot-bin alarm in AC-03. Confirm that the control is reachable and operable and that the command feedback and reported state (warning alarm reports on) are visible. Also verify that the dashboard retrieval error in AC-16 is readable in the phone layout.

Record the submitted revision, browser, smartphone profile, viewport dimensions and orientation, reading shown, control exercised and observed outcome. Capture any failure with a screenshot or reproducible description, then rerun the affected check after fixing it.

## US-02 — Respond to a full, hot or heavy bin

As a waste collection officer, I want the bin to report the result of my command so that I can choose an appropriate response to its readings.

Trace `S04-C01` · `S04-R01` · `S04-X01`.

```gherkin
Scenario: AC-02 S04-C01
  Given Synthetic BIN-01 fill_level is 90 %, satisfying fill at least 85% and weight below safe limit.
  When Inject S04-X01 and issue authorised compact command.
  Then compactor reports on; occupied volume falls from 90% to 65%; SQL and browser show 90 % with source event ID.
```

Trace `S04-C02` · `S04-R02` · `S04-X02`.

```gherkin
Scenario: AC-03 S04-C02
  Given Synthetic BIN-01 bin_temperature is 65 deg C, satisfying temperature above 60 deg C.
  When Inject S04-X02 and issue authorised activate alarm command.
  Then warning alarm reports on; hot-bin warning is visible; SQL and browser show 65 deg C with source event ID.
```

Trace `S04-C03` · `S04-R03` · `S04-X03`.

```gherkin
Scenario: AC-04 S04-C03
  Given Synthetic BIN-01 bin_weight is 110 kg, satisfying weight at least 100 kg.
  When Inject S04-X03 and issue authorised lock deposits command.
  Then bin lock reports locked; new deposit is refused; SQL and browser show 110 kg with source event ID.
```

Trace `S04-C05` · `S04-R05` · `S04-X05`.

```gherkin
Scenario: AC-05 S04-C05
  Given fill at least 85% and weight below 100 kg
  When Process fixed synthetic input and inspect SQL, browser and reported state.
  Then compaction lowers occupied volume; SQL and browser show the same source event ID and status.
```

Trace `S04-C06` · `S04-R06` · `S04-X06`.

```gherkin
Scenario: AC-06 S04-C06
  Given temperature above 60 deg C
  When Process fixed synthetic input and inspect SQL, browser and reported state.
  Then alarm on; SQL and browser show the same source event ID and status.
```

Trace `S04-C07` · `S04-R07` · `S04-X07`.

```gherkin
Scenario: AC-07 S04-C07
  Given weight at least 100 kg
  When Process fixed synthetic input and inspect SQL, browser and reported state.
  Then deposits locked; SQL and browser show the same source event ID and status.
```

## US-03 — Close a lid left open

As a waste collection officer, I want a lid left open to close after a short delay so that the bin returns to its closed state.

Trace `S04-C04` · `S04-R04` · `S04-X04`.

```gherkin
Scenario: AC-08 S04-C04
  Given Synthetic BIN-01 lid_status is open enum, satisfying lid open for 30 s.
  When Inject S04-X04 and issue authorised close lid command.
  Then lid motor reports closed; lid state becomes closed; SQL and browser show open enum with source event ID.
```

Trace `S04-C08` · `S04-R08` · `S04-X08`.

```gherkin
Scenario: AC-09 S04-C08
  Given lid open for at least 30 s
  When Process fixed synthetic input and inspect SQL, browser and reported state.
  Then lid closed at 30 s, open at 29 s; SQL and browser show the same source event ID and status.
```

## US-04 — Record a collection

As a waste collection officer, I want the collection to clear the old fill state and alert so that the next crew sees current information.

Trace `S04-C09` · `S04-R09` · `S04-X09`.

```gherkin
Scenario: AC-10 S04-C09
  Given bin collected with record COL-01
  When Process fixed synthetic input and inspect SQL, browser and reported state.
  Then record timestamp and reset fill; alert cleared; SQL and browser show the same source event ID and status.
```

## US-05 — Confirm the result of a remote command

As a waste collection officer, I want a state report from the device so that I can verify the effect of an accepted command.

Trace `S04-C22` · `S04-R22` · `S04-X22`.

```gherkin
Scenario: AC-11 S04-C22
  Given Authorised operator and synthetic device.
  When Send network command and observe state topic and updated process value.
  Then Command accepted; compactor reports on and occupied volume falls from 90% to 65%.
```

## US-06 — Trace a reading and verify recovery

As a system operator, I want to find where a reading failed so that I can explain what happened and check that service has recovered.

Trace `S04-C21` · `S04-R21` · `S04-X21`.

```gherkin
Scenario: AC-12 S04-C21
  Given Required numeric value is missing.
  When Inject malformed JSON value through simulator.
  Then Rejected; no raw row and no SQL row for event ID.
```

### F-01 · Reliability investigation

Trace `S04-C23` · `S04-R23` · `S04-X23`.

```gherkin
Scenario: AC-13 S04-C23
  Given Clean synthetic run with known event-ID lookup.
  When Publish same event ID twice
  Then Exactly one raw and one SQL record; duplicate recorded without duplicate effect.
```

Inspect: Capture independent MQTT observation, raw/SQL event-ID queries, service status, safe API response and post-recovery query. Reset and rerun: Restore service/write path, clear only this synthetic run, restart from documented seed and rerun the same fixture.

### F-02 · Reliability investigation

Trace `S04-C24` · `S04-R24` · `S04-X24`.

```gherkin
Scenario: AC-14 S04-C24
  Given Clean run; failed and fresh event IDs absent from raw and SQL.
  When Inject one SQL write failure for failed ID, restore writes, query failed ID, then publish fresh post-restore ID.
  Then Failed ID: raw present, SQL absent (missed unless explicit documented replay is run). Fresh ID: one raw and one SQL row. Evidence states whether failed ID was missed or recovered; no implicit retry claim.
```

Inspect: Record independent MQTT observation, raw and SQL queries for both failed and fresh IDs, injected write error, restore action and any explicit replay command. Reset and rerun: Clear only the scoped synthetic run, restore database writes, verify both IDs absent, then run failed-write and fresh-event sequence again.

### F-03 · Reliability investigation

Trace `S04-C25` · `S04-R25` · `S04-X25`.

```gherkin
Scenario: AC-15 S04-C25
  Given Clean synthetic run with known event-ID lookup.
  When Publish invalid numeric field
  Then Rejected with reason; neither raw nor SQL row created.
```

Inspect: Capture independent MQTT observation, raw/SQL event-ID queries, service status, safe API response and post-recovery query. Reset and rerun: Restore service/write path, clear only this synthetic run, restart from documented seed and rerun the same fixture.

### F-04 · Reliability investigation

Trace `S04-C26` · `S04-R26` · `S04-X26`.

```gherkin
Scenario: AC-16 S04-C26
  Given Clean synthetic run with known event-ID lookup.
  When Stop SQL read or inject read failure
  Then API returns safe HTTP 503 without internal details; after restart, same event is readable.
```

Inspect: Capture independent MQTT observation, raw/SQL event-ID queries, service status, safe API response and post-recovery query. Reset and rerun: Restore service/write path, clear only this synthetic run, restart from documented seed and rerun the same fixture.

## US-07 — Measure the time saved on a routine check

As a team lead, I want to compare the manual task with the prototype so that I can judge whether the change saves staff time.

Trace `S04-C30` · `S04-R30` · `S04-X30` · `S04-X31`.

```gherkin
Scenario: AC-17 S04-C30
  Given Fixed synthetic task: BIN-01 fill 90% and BIN-02 fill 30%, both 80 kg. Correct answer: BIN-01 is selected for collection.
  When Present the identical task to the same role; time manual baseline and implemented prototype from task presentation to correct answer with the same stopwatch procedure.
  Then Record two observed elapsed times in s and their prototype-minus-baseline difference in s; answer is correct in both runs. Before execution, elapsed times and difference are null; annual net/payback remain null without sourced frequency/cost data.
```

## Workstreams

| Workstream | Handoff | Verification |
| --- | --- | --- |
| W1 · Device and gateway | Publish typed telemetry and accept scoped commands | S04-C01, S04-C23 (F-01) |
| W2 · Ingestion and raw storage | Broker event ID into accepted raw row | S04-C02, S04-C24 (F-02) |
| W3 · Processing and SQL | Raw event ID into typed SQL row | S04-C03, S04-C25 (F-03) |
| W4 · Dashboard and control | SQL result to browser and network command to reported effect | S04-C04, S04-C26 (F-04) |
| W5 · Failure and recovery | Orchestrate service boundaries and reset | S04-C20, S04-C30 (shared) |
| W6 · Reproducibility and cost | Two clean runs, comparison and ZIP | S04-C20, S04-C30 (shared) |

## Implementation and evidence

Use synthetic data and QoS 1 UTF-8 JSON over `128-354/s04/{run_id}`. Observe independently; separate telemetry, command and reported state. Document injection, read-only raw and SQL queries, dashboard, permissions, reset and timeouts. See [student guide](STUDENT-GUIDE.md), [rubric](RUBRIC.md), and [fixtures](fixtures/scenario-cases.yml).

For the cost experiment use the same operator, task presentation and stopwatch for baseline and prototype; record measured seconds and prototype minus baseline. Record actual development hours and supported cost inputs in `evidence/cost-benefit.yml`; leave unsupported projections null.

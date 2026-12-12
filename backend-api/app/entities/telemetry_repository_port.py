from collections.abc import Mapping
from datetime import datetime
from typing import Protocol, Any


class TelemetryRepositoryPort(Protocol):
    """Data access for the telemetry use cases: reads, plus the S04 command record."""
    def health(self) -> None: ...
    def history(self, filters: dict[str, Any], limit: int, offset: int) -> tuple[list, int]: ...
    def latest(self, filters: dict[str, Any]) -> list: ...
    def traces(self, filters: dict[str, Any], limit: int, offset: int) -> tuple[list, int]: ...

    # S04 US-01 reads. Each returns one processed (SQL) reading as a mapping with
    # the keys event_id, device_id, sensor_field, value, unit, status and
    # observed_at (timezone-aware UTC datetime), or None when nothing matches.
    # Database failures propagate as psycopg.Error so the API can answer 503.
    def get_reading(self, event_id: str) -> Mapping[str, Any] | None: ...
    # Without sensor_field: the newest reading of any field (US-01). With it: the
    # newest reading of that field only (US-02 safety rules, e.g. "bin_weight").
    def latest_bin_state(self, device_id: str, sensor_field: str | None = None) -> Mapping[str, Any] | None: ...

    # S04 US-02. Persist one accepted command before it is published. Keys:
    # command_id (str UUID, also the MQTT event_id), run_id, device_id, command,
    # state ("pending"), requested_role, requested_at (UTC datetime) and
    # basis_event_ids (source event IDs of the readings that satisfied the rule).
    def create_command(self, command: Mapping[str, Any]) -> None: ...

    # S04 US-05. One stored command by ID, or None. Keys: command_id, device_id,
    # command, state ("pending" or "observed"; timed_out is derived from
    # requested_at, never stored), requested_at, reported_state and reported_at
    # (both None until a report is recorded).
    def get_command(self, command_id: str) -> Mapping[str, Any] | None: ...
    # Record the device-reported state. Update only while the command is still
    # pending (UPDATE ... WHERE state = 'pending') so a duplicate report never
    # overwrites the first one; reported_at is the server receive time (UTC).
    def mark_command_reported(self, command_id: str, reported_state: str, reported_at: datetime) -> None: ...

    # S04 run-scoped reset. Delete only rows belonging to this synthetic run_id,
    # across every S04 table, in one transaction, and return the deleted row count
    # per table name (include tables with 0). Never touch other runs or Lesson 11 data.
    def reset_run(self, run_id: str) -> Mapping[str, int]: ...

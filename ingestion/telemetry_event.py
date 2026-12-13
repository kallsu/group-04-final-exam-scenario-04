from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID


@dataclass(frozen=True, slots=True)
class TelemetryEvent:
    """A transformed sensor reading, independent of its ingestion trace."""

    # UUID for Lesson 11 Gateway envelopes; text such as "s04-trace-01" for S04.
    event_id: UUID | str
    device_id: str
    metric: str
    observed_at: datetime
    numeric_value: Decimal | None
    boolean_value: bool | None
    unit: str | None
    raw_event: dict[str, Any]
    received_at: datetime | None = None
    # S04: run scope for resets, and the lid_status enum ("open"/"closed").
    run_id: str | None = None
    text_value: str | None = None
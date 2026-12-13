from datetime import datetime
import re
from typing import Annotated, Literal
from uuid import UUID
from fastapi import APIRouter, Path, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from app.models.utc_datetime import UtcDateTime

# Synthetic IDs such as s04-trace-01 or BIN-01; anything else is rejected with 400.
UUID_TEXT = re.compile(r"[0-9A-Fa-f]{8}(-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}")
S04_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$"
EventId = Annotated[str, Path(pattern=S04_ID_PATTERN, examples=["s04-trace-01"])]
DeviceId = Annotated[str, Path(pattern=S04_ID_PATTERN, examples=["BIN-01"])]
Metric = Literal["temperature", "pm25", "smoke", "leak", "fill_level", "bin_temperature", "bin_weight", "lid_status"]
ERROR_ENVELOPE = {"content": {"application/json": {"example": {"error": {"code": "string", "message": "string"}}}}}


class S04Reading(BaseModel):
    """One processed bin reading, traceable to its source event ID."""
    event_id: str
    device_id: str
    sensor_field: str
    value: int | float | str | bool | None
    unit: str | None
    status: str
    observed_at: datetime


class TelemetryRoutes:
    """Expose read-only telemetry use cases through HTTP routes."""

    def __init__(self, service):
        self.service = service
        self.router = APIRouter(prefix="/api/v1")
        # Register bound methods so each router uses its own service instance.
        self.router.add_api_route("/health", self.health, methods=["GET"])
        self.router.add_api_route("/telemetry", self.history, methods=["GET"])
        self.router.add_api_route("/telemetry/latest", self.latest, methods=["GET"])
        self.router.add_api_route("/traces", self.traces, methods=["GET"])
        s04_responses = {404: {"description": "Not found", **ERROR_ENVELOPE},
                         503: {"description": "Database unavailable", **ERROR_ENVELOPE}}
        self.router.add_api_route("/s04/events/{event_id}", self.s04_event, methods=["GET"],
                                  response_model=S04Reading, responses=s04_responses)
        self.router.add_api_route("/s04/bins/{device_id}/latest", self.s04_bin_latest, methods=["GET"],
                                  response_model=S04Reading, responses=s04_responses)

    def health(self):
        """Check the API and its database."""
        return self.service.health()

    def history(
        self,
        start: datetime | None = None,
        end: datetime | None = None,
        device_id: str | None = None,
        metric: Metric | None = None,
        limit: int = Query(500, ge=1, le=1000),
        offset: int = Query(0, ge=0),
    ):
        """Read a time-ordered page of telemetry."""
        return self.service.history(
            UtcDateTime.parse(start),
            UtcDateTime.parse(end),
            device_id,
            metric,
            limit,
            offset,
        )

    def latest(
        self,
        device_id: str | None = None,
        metric: Metric | None = None,
    ):
        """Read the latest observation for each device and metric."""
        return self.service.latest(device_id, metric)

    def s04_event(self, event_id: EventId):
        """Read one processed bin reading by its source event ID (US-01 AC-01)."""
        return self.service.reading(event_id) or self._not_found("No reading has this event ID.")

    def s04_bin_latest(self, device_id: DeviceId):
        """Read the newest processed reading for one bin (US-01 AC-01)."""
        return self.service.latest_bin_state(device_id) or self._not_found("No reading exists for this bin.")

    @staticmethod
    def _not_found(message):
        return JSONResponse(status_code=404, content={"error": {"code": "not_found", "message": message}})

    def traces(
        self,
        page: int = Query(1, ge=1),
        page_size: int = Query(50, ge=1, le=100),
        trace_id: UUID | None = None,
        event_id: str | None = Query(None, pattern=S04_ID_PATTERN, examples=["s04-trace-01"]),
        device_id: str | None = None,
        stage: (
            Literal[
                "mqtt_received",
                "message_validated",
                "message_rejected",
                "queue_enqueued",
                "queue_enqueue_failed",
                "raw_inserted",
                "raw_duplicate",
                "raw_write_failed",
                "transform_started",
                "transform_succeeded",
                "transform_failed",
                "database_write_started",
                "database_inserted",
                "database_duplicate",
                "database_write_failed",
            ]
            | None
        ) = None,
        outcome: (
            Literal["started", "succeeded", "rejected", "duplicate", "failed"] | None
        ) = None,
        start: datetime | None = None,
        end: datetime | None = None,
    ):
        """Read filtered ingestion stages, newest first. event_id is an S04 ID or a UUID (US-06)."""
        if event_id is not None and UUID_TEXT.fullmatch(event_id):
            event_id = event_id.lower()  # UUIDs are stored in lower case
        return self.service.traces(
            dict(
                trace_id=trace_id,
                event_id=event_id,
                device_id=device_id,
                stage=stage,
                outcome=outcome,
                start=UtcDateTime.parse(start),
                end=UtcDateTime.parse(end),
            ),
            page,
            page_size,
        )

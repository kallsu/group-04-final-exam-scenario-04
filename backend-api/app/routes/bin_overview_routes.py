from datetime import datetime
from typing import Annotated, Literal
from fastapi import APIRouter, Body, Depends, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from app.routes.telemetry_routes import DeviceId, ERROR_ENVELOPE, S04_ID_PATTERN

Value = int | float | str | None
AlertType = Literal["full", "hot", "heavy", "lid_open"]


class BinReading(BaseModel):
    event_id: str | None
    sensor_field: str
    value: Value
    unit: str | None
    status: str
    observed_at: datetime
    received_at: datetime


class BinReadings(BaseModel):
    fill_level: BinReading | None
    bin_temperature: BinReading | None
    bin_weight: BinReading | None
    lid_status: BinReading | None


class ActuatorState(BaseModel):
    reported_state: str
    command_id: str | None
    reported_at: datetime


class BinActuators(BaseModel):
    compactor: ActuatorState | None
    warning_alarm: ActuatorState | None
    bin_lock: ActuatorState | None
    lid_motor: ActuatorState | None


class BinAlert(BaseModel):
    bin_id: str
    alert_type: AlertType
    source_event_id: str | None
    value: Value
    unit: str | None
    observed_at: datetime


class Collection(BaseModel):
    collection_id: str
    bin_id: str
    collected_at: datetime
    fill_before_pct: int | float | None
    fill_after_pct: int | float
    source_event_id: str | None


class RecordedCollection(Collection):
    alerts_cleared: list[AlertType]


class BinOverview(BaseModel):
    bin_id: str
    thresholds: dict[str, int | float]
    readings: BinReadings
    actuators: BinActuators
    alerts: list[BinAlert]
    last_collection: Collection | None


class BinOverviewPage(BaseModel):
    items: list[BinOverview]


class BinAlertPage(BaseModel):
    items: list[BinAlert]


class CollectionPage(BaseModel):
    items: list[Collection]


class BinOverviewRoutes:
    """Read bins, alerts and collections; only an operator may record a collection."""
    def __init__(self, service, authorise):
        self.service = service
        self.router = APIRouter(prefix="/api/v1")
        errors = {status: {"description": text, **ERROR_ENVELOPE} for status, text in (
            (401, "Missing or invalid Bearer credential"), (403, "Caller is not an operator"), (404, "Unknown bin"),
            (409, "collection_id already recorded"), (503, "Database unavailable"))}

        def operator(request: Request):
            return authorise(request.headers.getlist("authorization"))

        # Dependencies run before path and body validation, so authorisation is decided first.
        def collect(device_id: DeviceId, role: Annotated[str, Depends(operator)],
                    payload: object = Body(..., examples=[{"collection_id": "COL-01", "source_event_id": "s04-rule-09"}])):
            """Record a collection: fill resets to 0 % and alerts clear (US-04 AC-10)."""
            return self.service.collect(role, device_id, payload)

        add = self.router.add_api_route
        add("/s04/bins", self.bins, methods=["GET"], response_model=BinOverviewPage, responses={503: errors[503]})
        add("/s04/bins/{device_id}", self.bin, methods=["GET"], response_model=BinOverview,
            responses={404: errors[404], 503: errors[503]})
        add("/s04/alerts", self.alerts, methods=["GET"], response_model=BinAlertPage, responses={503: errors[503]})
        add("/s04/collections", self.collections, methods=["GET"], response_model=CollectionPage,
            responses={503: errors[503]})
        add("/s04/bins/{device_id}/collections", collect, methods=["POST"], status_code=201,
            response_model=RecordedCollection, responses=errors)

    def bins(self):
        """Read every bin's newest readings, reported actuator states, open alerts and last collection."""
        return self.service.bins()

    def bin(self, device_id: DeviceId):
        """Read the same overview for one bin."""
        result = self.service.bin(device_id)
        if result is None:
            return JSONResponse(status_code=404, content={"error": {"code": "not_found", "message": "Unknown bin."}})
        return result

    def alerts(self):
        """Read the open alerts of every bin."""
        return self.service.alerts()

    def collections(self, device_id: str | None = Query(None, pattern=S04_ID_PATTERN),
                    limit: int = Query(50, ge=1, le=100)):
        """Read recorded collections, newest first."""
        return self.service.collections(device_id, limit)

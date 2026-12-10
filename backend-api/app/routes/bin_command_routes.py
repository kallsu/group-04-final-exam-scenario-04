from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID
from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from app.routes.telemetry_routes import DeviceId, ERROR_ENVELOPE


class BinCommandStatus(BaseModel):
    """Command acceptance and device-reported result, correlated by command_id (US-05)."""
    command_id: str
    command: str
    state: Literal["pending", "observed", "timed_out"]
    reported_state: str | None
    reported_at: datetime | None


class BinCommandRoutes:
    def __init__(self, service):
        self.service = service
        self.router = APIRouter(prefix="/api/v1")
        responses = {status: {"description": description, **ERROR_ENVELOPE} for status, description in (
            (401, "Missing or invalid Bearer credential"), (403, "Caller is not an operator"),
            (409, "Safety rule not met, or latest reading missing or stale"),
            (503, "Database or MQTT publication unavailable"))}

        # Dependencies run before path and body validation, so authorisation is decided first.
        def command(device_id: DeviceId, role: Annotated[str, Depends(self.operator)],
                    payload: object = Body(..., examples=[{"command": "compact"}])):
            """Issue compact, activate alarm, lock deposits or close lid (US-02)."""
            return self.service.command(role, device_id, payload)

        self.router.add_api_route("/s04/bins/{device_id}/commands", command, methods=["POST"],
                                  status_code=202, responses=responses)
        self.router.add_api_route("/s04/bins/{device_id}/commands/{command_id}", self.status, methods=["GET"],
                                  response_model=BinCommandStatus,
                                  responses={404: {"description": "Unknown command for this bin", **ERROR_ENVELOPE},
                                             503: {"description": "Database unavailable", **ERROR_ENVELOPE}})

    def status(self, device_id: DeviceId, command_id: UUID):
        """Read whether the bin reported the command's effect: pending, observed or timed_out (US-05)."""
        result = self.service.command_status(device_id, str(command_id))
        if result is None:
            return JSONResponse(status_code=404, content={"error": {"code": "not_found",
                                                                    "message": "No such command for this bin."}})
        return result

    def operator(self, request: Request):
        return self.service.authorise(request.headers.getlist("authorization"))

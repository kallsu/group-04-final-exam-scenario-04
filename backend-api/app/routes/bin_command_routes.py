from typing import Annotated
from fastapi import APIRouter, Body, Depends, Request
from app.routes.telemetry_routes import DeviceId, ERROR_ENVELOPE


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

    def operator(self, request: Request):
        return self.service.authorise(request.headers.getlist("authorization"))

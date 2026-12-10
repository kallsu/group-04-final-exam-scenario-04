"""Authorise, safety-check, record and publish S04 bin commands (US-02).

A 202 means the command was recorded and the broker acknowledged it; the
device-reported effect arrives separately on the state topic, carrying this
command_id as its source event_id.
"""
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from app.demo_identity import DemoIdentity, S04DemoRoles
from app.entities.bin_command import BinCommandError, check_rule, command_request, required_fields
from app.entities.bin_command_transport_port import BinCommandTransportPort
from app.entities.telemetry_repository_port import TelemetryRepositoryPort


class BinCommandService:
    def __init__(self, repository: TelemetryRepositoryPort, transport: BinCommandTransportPort,
                 utcnow=lambda: datetime.now(timezone.utc), max_age=timedelta(seconds=60)):
        self.repository, self.transport = repository, transport
        self.utcnow, self.max_age = utcnow, max_age
        self.identity = DemoIdentity(S04DemoRoles())

    def start(self):
        self.transport.start()

    def stop(self):
        self.transport.stop()

    def authorise(self, authorization_headers):
        """Return the caller's server-side role; the request body never grants a role."""
        role = self.identity.resolve(authorization_headers)
        if role is None:
            raise BinCommandError(401, "unauthenticated", "A valid Bearer credential is required.",
                                  headers={"WWW-Authenticate": "Bearer"})
        if role != "operator":
            raise BinCommandError(403, "forbidden", "Only an operator may command bins.")
        return role

    def command(self, role, device_id, payload):
        command = command_request(payload)
        now = self.utcnow()
        readings = {field: self.repository.latest_bin_state(device_id, field) for field in required_fields(command)}
        basis_event_ids = check_rule(command, readings, now, self.max_age)
        command_id = str(uuid4())
        # Record before publish so a reported state can never precede its command record.
        self.repository.create_command(dict(
            command_id=command_id, run_id=self.transport.run_id, device_id=device_id, command=command,
            state="pending", requested_role=role, requested_at=now, basis_event_ids=basis_event_ids))
        try:
            published = self.transport.publish(dict(event_id=command_id, run_id=self.transport.run_id,
                                                    device_id=device_id, command=command), timeout=2)
        except Exception:
            published = False
        if not published:
            raise BinCommandError(503, "publication_failed", "MQTT publication was not acknowledged.")
        return {"command_id": command_id, "state": "pending"}

"""Authorise, safety-check, record and publish S04 bin commands (US-02).

A 202 means the command was recorded and the broker acknowledged it; the
device-reported effect arrives separately on the state topic, carrying this
command_id as its source event_id.
"""
from datetime import datetime, timedelta, timezone
import logging
from uuid import uuid4
from app.demo_identity import DemoIdentity, S04DemoRoles
from app.entities.bin_command import (BinCommandError, check_rule, command_request, command_status,
                                      required_fields, state_report)
from app.entities.bin_command_transport_port import BinCommandTransportPort
from app.entities.telemetry_repository_port import TelemetryRepositoryPort


class BinCommandService:
    def __init__(self, repository: TelemetryRepositoryPort, transport: BinCommandTransportPort,
                 utcnow=lambda: datetime.now(timezone.utc), max_age=timedelta(seconds=60)):
        self.repository, self.transport = repository, transport
        self.utcnow, self.max_age = utcnow, max_age
        self.identity = DemoIdentity(S04DemoRoles())

    def start(self):
        self.transport.start(self.receive_state)

    def stop(self):
        self.transport.stop()

    def authorise(self, authorization_headers):
        """Return the caller's server-side role; the request body never grants a role."""
        role = self.identity.resolve(authorization_headers)
        if role is None:
            raise BinCommandError(401, "unauthenticated", "A valid Bearer credential is required.",
                                  headers={"WWW-Authenticate": "Bearer"})
        if role != "operator":
            raise BinCommandError(403, "forbidden", "This action requires the operator role.")
        return role

    def reset_run(self, role, run_id):
        """Delete one synthetic run's S04 rows; database errors propagate to the 503 handler."""
        deleted = {str(table): int(count) for table, count in self.repository.reset_run(run_id).items()}
        logging.info("S04 run %s reset by %s; deleted rows: %s", run_id, role, deleted)
        return {"run_id": run_id, "deleted": deleted}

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

    def receive_state(self, device_id, payload):
        """Record a device state report for its pending command (US-05); return True if recorded.

        Malformed reports, unknown command IDs, another bin's command and
        commands already observed or timed out are ignored.
        """
        try:
            command_id, reported_state, refused = state_report(device_id, payload)
        except ValueError:
            logging.warning("Discarded invalid S04 state report from %s", device_id)
            return False
        command = self.repository.get_command(command_id)
        now = self.utcnow()
        if command is None or command["device_id"] != device_id or command_status(command, now) != "pending":
            logging.info("Ignored S04 state report for an unknown or handled command")
            return False
        self.repository.mark_command_reported(command_id, reported_state, now, refused)
        return True

    def command_status(self, device_id, command_id):
        """Return the command's effective status, or None if it is unknown for this bin."""
        command = self.repository.get_command(command_id)
        if command is None or command["device_id"] != device_id:
            return None
        state = command_status(command, self.utcnow())
        reported = state in ("observed", "refused")
        return dict(command_id=command["command_id"], command=command["command"], state=state,
                    reported_state=command["reported_state"] if reported else None,
                    reported_at=command["reported_at"] if reported else None)

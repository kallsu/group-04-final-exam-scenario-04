"""Bin overview, derived alerts and collection records for the phone dashboard (US-01, US-04)."""
import logging
from app.entities.bin_command import BinCommandError
from app.entities.bin_overview import collection, collection_request, open_alerts, overview
from app.entities.telemetry_repository_port import TelemetryRepositoryPort


class BinOverviewService:
    def __init__(self, repository: TelemetryRepositoryPort, run_id: str):
        # New collections carry the backend's run ID, so a run-scoped reset removes them.
        self.repository, self.run_id = repository, run_id

    def bins(self):
        return {"items": [overview(status) for status in self.repository.bin_statuses()]}

    def bin(self, device_id):
        """Return one bin's overview, or None if the bin is unknown."""
        status = self.repository.bin_status(device_id)
        return overview(status) if status is not None else None

    def alerts(self):
        return {"items": [alert for status in self.repository.bin_statuses() for alert in open_alerts(status)]}

    def collections(self, device_id, limit):
        return {"items": [collection(row) for row in self.repository.collections(device_id, limit)]}

    def collect(self, role, device_id, payload):
        """Record a collection: the fill resets to 0 % and the bin's alerts clear (AC-10)."""
        collection_id, source_event_id = collection_request(payload)
        status = self.repository.bin_status(device_id)
        if status is None:
            raise BinCommandError(404, "not_found", "Unknown bin.")
        fill = status["readings"]["fill_level"]
        # The server decides the fill before collection; the caller cannot supply it.
        result = self.repository.record_collection(
            collection_id, device_id, fill_before_pct=fill["value"] if fill else None, fill_after_pct=0,
            source_event_id=source_event_id or (fill["event_id"] if fill else None), run_id=self.run_id)
        if not result["inserted"]:
            raise BinCommandError(409, "duplicate_collection", "This collection_id is already recorded.")
        logging.info("S04 collection %s recorded for %s by %s", collection_id, device_id, role)
        return dict(collection(result["collection"]),
                    alerts_cleared=[alert["alert_type"] for alert in open_alerts(status)])

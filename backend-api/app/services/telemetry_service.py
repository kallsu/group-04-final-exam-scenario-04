from datetime import datetime, timedelta, timezone
from decimal import Decimal
from app.entities.telemetry_repository_port import TelemetryRepositoryPort

S04_READING_FIELDS = ("event_id", "device_id", "sensor_field", "value", "unit", "status", "observed_at")


class TelemetryService:
    """Coordinate read-only dashboard and trace use cases."""
    def __init__(self, repository: TelemetryRepositoryPort):
        self.repository = repository

    def health(self):
        """Confirm the data store is reachable."""
        self.repository.health()
        return {"status": "ok", "database": "ok", "checked_at": datetime.now(timezone.utc)}

    def history(self, start, end, device_id, metric, limit, offset):
        """Apply the default time window and return a history page."""
        end = end or datetime.now(timezone.utc)
        start = start or end - timedelta(minutes=5)
        if start >= end:
            raise ValueError("start must be earlier than end")
        rows, total = self.repository.history(dict(start=start, end=end, device_id=device_id, metric=metric), limit, offset)
        return dict(items=rows, total=total, limit=limit, offset=offset)

    def latest(self, device_id, metric):
        """Return current readings without inventing absent sensors."""
        return dict(items=self.repository.latest(dict(device_id=device_id, metric=metric)), checked_at=datetime.now(timezone.utc))

    def traces(self, filters, page, page_size):
        """Return a trace page and its total page count."""
        if filters.get("start") and filters.get("end") and filters["start"] >= filters["end"]:
            raise ValueError("start must be earlier than end")
        rows, total = self.repository.traces(filters, page_size, (page - 1) * page_size)
        return dict(items=rows, page=page, page_size=page_size, total=total, total_pages=(total + page_size - 1) // page_size)

    def reading(self, event_id):
        """Return one processed S04 reading by source event ID, or None."""
        return self._s04_reading(self.repository.get_reading(event_id))

    def latest_bin_state(self, device_id):
        """Return the newest processed S04 reading for one bin, or None."""
        return self._s04_reading(self.repository.latest_bin_state(device_id))

    @staticmethod
    def _s04_reading(row):
        # Copy only the published fields so storage columns never leak to clients.
        if row is None:
            return None
        reading = {field: row[field] for field in S04_READING_FIELDS}
        if isinstance(reading["value"], Decimal):
            # NUMERIC columns arrive as Decimal; keep 90 as 90 rather than "90".
            value = reading["value"]
            reading["value"] = int(value) if value == value.to_integral_value() else float(value)
        return reading

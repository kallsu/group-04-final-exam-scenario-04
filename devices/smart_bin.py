
"""Smart Bin Simulator - Scenario S04."""

from dataclasses import dataclass
import time


@dataclass
class SmartBin:
    device_id: str
    fill_level: float = 90.0
    temperature: float = 35.0
    weight: float = 80.0
    lid_status: str = "closed"
    lid_opened_at: float | None = None

    compactor: str = "off"
    alarm: str = "off"
    lock_status: str = "unlocked"

    def get_readings(self):
        return {
            "fill_level": self.fill_level,
            "bin_temperature": self.temperature,
            "bin_weight": self.weight,
            "lid_status": self.lid_status,
        }

    def get_status(self):
        return {
            "device_id": self.device_id,
            "compactor": self.compactor,
            "alarm": self.alarm,
            "lock_status": self.lock_status,
            **self.get_readings(),
        }

    def compact(self):
        if self.fill_level >= 85 and self.weight < 100:
            self.compactor = "on"
            self.fill_level = max(0, self.fill_level - 25)
            return True
        return False

    def activate_alarm(self):
        if self.temperature > 60:
            self.alarm = "on"
            return True
        return False

    def lock_deposits(self):
        if self.weight >= 100:
            self.lock_status = "locked"
            return True
        return False

    def open_lid(self, now=None):
        if self.lid_status != "open" or self.lid_opened_at is None:
            self.lid_opened_at = (
                time.monotonic() if now is None else now
            )
        self.lid_status = "open"

    def close_lid(self):
        self.lid_status = "closed"
        self.lid_opened_at = None
        return True

    def lid_open_duration(self, now=None):
        if self.lid_opened_at is None:
            return 0

        current = time.monotonic() if now is None else now
        return max(0, current - self.lid_opened_at)

    def lid_closure_due(self, now=None):
        return (
            self.lid_status == "open"
            and self.lid_open_duration(now) >= 30
        )
    
    def deposit(self, weight_kg, fill_pct):
        if self.lock_status == "locked":
            return False

        if weight_kg <= 0 or fill_pct <= 0:
            return False

        self.weight += weight_kg
        self.fill_level = min(100, self.fill_level + fill_pct)
        return True

    def collect(self):
        self.fill_level = 0
        self.weight = 0
        self.alarm = "off"
        self.compactor = "off"
        self.lock_status = "unlocked"
        self.lid_status = "closed"
        self.lid_opened_at = None
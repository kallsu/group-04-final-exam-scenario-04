from typing import Callable, Protocol


class BinCommandTransportPort(Protocol):
    run_id: str

    @property
    def connected(self) -> bool: ...
    def start(self, on_state: Callable[[str, object], None]) -> None:
        """Connect and deliver each parsed state report as on_state(device_id, payload)."""
        ...
    def stop(self) -> None: ...
    def publish(self, payload: dict, timeout: float) -> bool:
        """Publish to the payload's device command topic; wait at most timeout seconds for PUBACK."""
        ...

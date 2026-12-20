from __future__ import annotations

from typing import Protocol

from .link import Link


class Backend(Protocol):
    name: str
    dev: bool

    def request(self, cmd: int, payload: bytes = b"", timeout: float | None = None): ...
    def events(self, max_items: int = 100): ...
    def close(self) -> None: ...


class RealBackend:
    name = "real"
    dev = False

    def __init__(self, port: str):
        self.link = Link(port)

    def request(self, cmd, payload=b"", timeout=None):
        return self.link.request(cmd, payload, timeout)

    def events(self, max_items=100):
        return self.link.events(max_items)

    def close(self):
        self.link.close()

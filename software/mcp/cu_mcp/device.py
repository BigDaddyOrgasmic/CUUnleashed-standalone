import json
import threading
import time

from . import protocol as p
from .errors import ApiError


class Device:
    def __init__(self, backend, settings):
        self.backend = backend
        self.settings = settings
        self.lease = 0
        self.reader = False
        self.kind = None
        self.last_call = 0.0
        self.capabilities: set[int] = set()
        self._correlation = 0
        self.closed = False

    @property
    def dev(self) -> bool:
        return any(c in self.capabilities for c in (1500, 1501))

    def call(self, cmd, payload=b"", timeout=None):
        self.last_call = time.monotonic()
        return self.backend.request(cmd, payload, timeout)

    def reopen(self, port: str | None = None) -> str:
        self.end()
        self.backend.close()
        self.closed = False
        link = getattr(self.backend, "link", None)
        if link is not None:
            if port:
                link.port = port
            link.open()
            return link._path
        return self.backend.name

    def load_capabilities(self) -> None:
        body = self.call(1035).body
        self.capabilities = {int.from_bytes(body[i:i + 2], "big") for i in range(0, len(body) - 1, 2)}

    def info(self) -> dict:
        self.load_capabilities()
        version = self.call(1000).body
        return {
            "version": f"{version[0]}.{version[1]}" if len(version) >= 2 else "?",
            "git": self.call(1017).body.decode(errors="replace"),
            "model": self.call(1033).body[0],
            "battery": list(self.call(1025).body),
            "capabilities": sorted(self.capabilities),
            "dev": self.dev,
        }

    def api(self, operation, argument=0, body=b"", *, lease=None, timeout=5.0):
        self._correlation = (self._correlation + 1) & 0xFFFFFFFF or 1
        use = self.lease if lease is None else lease
        reply = self.call(p.WEB_API, p.encode_ble_request(
            self._correlation, operation, use, argument, body), timeout)
        if reply.status != p.STATUS_SUCCESS:
            raise ApiError(reply.status, reply.body)
        status, is_json, data = p.decode_ble_reply(reply.body)
        if status >= 300:
            raise ApiError(status, data)
        return (json.loads(data) if is_json else data)

    def command(self, cmd, payload=b""):
        data = self.api(p.OPERATION["COMMAND"], argument=cmd, body=payload, timeout=15)
        return int.from_bytes(data[:2], "big"), data[2:]

    def open_session(self, kind="reader"):
        if self.lease and self.kind != kind:
            self.end()
        if self.lease:
            return self.lease
        body = self.api(p.OPERATION["READER_SESSION" if kind == "reader" else "SLOT_SESSION"])
        # api() already json-decodes a JSON reply; tolerate a raw body too.
        self.lease = (body if isinstance(body, dict) else json.loads(body))["session"]
        self.kind = kind
        self.reader = kind == "reader"
        return self.lease

    def keepalive(self):
        if self.lease:
            self.api(p.OPERATION["KEEPALIVE"], lease=self.lease)

    def end(self):
        if self.lease:
            try:
                self.api(p.OPERATION["END"], lease=self.lease)
            finally:
                self.lease = 0
                self.kind = None

    def idle_expired(self) -> bool:
        idle = time.monotonic() - self.last_call
        return bool(self.lease) and idle >= self.settings.idle_disconnect_s

    def start_watchdog(self) -> None:
        def loop():
            while True:
                time.sleep(1)
                if not self.lease or self.closed:
                    continue
                idle = time.monotonic() - self.last_call
                try:
                    if idle >= self.settings.idle_disconnect_s:
                        self.end()
                        self.backend.close()
                    elif idle >= 10:
                        self.keepalive()
                except Exception:  # noqa: BLE001 — the watchdog must never die
                    self.lease = 0
        threading.Thread(target=loop, name="cu-idle", daemon=True).start()

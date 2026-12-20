from __future__ import annotations

import glob
import queue
import socket
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

import serial

from .errors import BusyError, DeviceTimeout, LinkError
from .protocol import Frame, FrameDecoder, encode_frame


@dataclass
class Event:
    cmd: int
    body: bytes
    at: float


def resolve_port(value: str) -> str:
    if value.startswith("tcp://"):
        return value
    if value and value != "auto":
        return value
    for pattern in ("/dev/serial/by-id/*Chameleon*", "/dev/serial/by-id/*ChameleonUltra*"):
        found = sorted(glob.glob(pattern))
        if found:
            return found[0]
    found = sorted(glob.glob("/dev/ttyACM*"))
    if found:
        return found[0]
    raise LinkError("no Chameleon Ultra found; set CU_MCP_PORT")


def busy_hint(port: str) -> str:
    try:
        done = subprocess.run(["fuser", "-v", port], check=False, capture_output=True,
                              text=True, timeout=2)
    except (OSError, subprocess.SubprocessError):
        return ""
    pids = [line.split()[0] for line in (done.stderr or "").splitlines()
            if line.strip() and line.split()[0].isdigit()]
    return f" Held by PID {', '.join(pids)} (close the console, GUI or another MCP)." if pids else ""


class Link:
    def __init__(self, port: str = "auto", *, timeout: float = 3.0,
                 factory: Callable[[str], object] | None = None):
        self.port = port
        self.timeout = timeout
        self._factory = factory
        self._transport = None
        self._path = ""
        self._closed = True
        self._pending: dict[int, queue.Queue] = {}
        self._events: list[Event] = []
        self._lock = threading.Lock()
        self._event_lock = threading.Lock()

    def open(self) -> Link:
        with self._lock:
            if not self._closed:
                return self
            self._path = resolve_port(self.port)
            try:
                if self._factory is None:
                    if self._path.startswith("tcp://"):
                        host, port = self._path[6:].rsplit(":", 1)
                        self._transport = socket.create_connection((host, int(port)), timeout=2)
                    else:
                        self._transport = serial.Serial(self._path, 115200, timeout=0.02, exclusive=True)
                else:
                    self._transport = self._factory(self._path)
                if self._transport is None:
                    raise LinkError("no transport")
            except (OSError, serial.SerialException) as exc:
                raise BusyError(f"cannot open {self._path}: {exc}{busy_hint(self._path)}") from exc
            self._closed = False
            threading.Thread(target=self._read_loop, name="cu-link", daemon=True).start()
            return self

    def close(self) -> None:
        self._closed = True
        transport, self._transport = self._transport, None
        if transport is not None:
            try:
                transport.close()
            except OSError:
                pass

    def _read_loop(self) -> None:
        decoder = FrameDecoder()
        while not self._closed:
            transport = self._transport
            if transport is None:
                break
            try:
                data = transport.read(256) if not self._path.startswith("tcp://") else transport.recv(256)
            except TypeError:
                # serial closed under us: the fd is already None
                break
            except (OSError, serial.SerialException):
                break
            if not data:
                time.sleep(0.005)
                continue
            for cmd, status, body in decoder.push(data):
                self._deliver(cmd, status, body)
        self._closed = True

    def _deliver(self, cmd: int, status: int, body: bytes) -> None:
        waiter = self._pending.get(cmd)
        if waiter is not None and cmd != 1091:
            waiter.put(Frame(status, body))
            return
        with self._event_lock:
            self._events.append(Event(cmd, body, time.monotonic()))
            del self._events[:-256]

    def _send(self, data: bytes) -> None:
        if self._path.startswith("tcp://"):
            self._transport.sendall(data)
        else:
            self._transport.write(data)

    def request(self, cmd: int, payload: bytes = b"", timeout: float | None = None) -> Frame:
        if self._closed:
            self.open()
        waiter: queue.Queue = queue.Queue(maxsize=1)
        self._pending[cmd] = waiter
        try:
            self._send(encode_frame(cmd, payload))
            return waiter.get(timeout=timeout or self.timeout)
        except queue.Empty as exc:
            raise DeviceTimeout(f"command {cmd} timed out") from exc
        finally:
            self._pending.pop(cmd, None)

    def events(self, max_items: int = 100) -> list[Event]:
        with self._event_lock:
            out, self._events = self._events[:max_items], self._events[max_items:]
        return out

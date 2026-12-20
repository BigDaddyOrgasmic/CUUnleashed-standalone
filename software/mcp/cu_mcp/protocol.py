"""Wire constants shared with the firmware. See data_cmd.h and net/ble_api.h."""
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

SOF = 0x11
MAX_BODY = 4096
STATUS_SUCCESS = 0x68
STATUS_PAR_ERR = 0x60
STATUS_NO_TAG_HF = 0x01
STATUS_NO_TAG_LF = 0x41

WEB_API = 1090
WEB_EVENT = 1091
BLE_VERSION = 1
BLE_REQUEST_HEADER = 12
BLE_RESPONSE_HEADER = 8
BLE_BODY_MAX = 1024
BLE_RESPONSE_MAX = 512

OPERATION = {
    "HELLO": 0, "DEVICE": 1, "SLOT": 2, "STATUS": 3, "READER_SESSION": 4,
    "SLOT_SESSION": 5, "KEEPALIVE": 6, "END": 7, "COMMAND": 8, "SETTINGS": 9,
    "SLOT_OPEN": 10, "SLOT_READ": 11, "SLOT_BEGIN": 12, "SLOT_WRITE": 13,
    "SLOT_COMMIT": 14, "SLOT_ACTIVATE": 15, "SLOT_NICK": 16, "SLOT_ENABLE": 17,
    "SLOT_CLEAR": 18, "TEAROFF_START": 19, "TEAROFF_STATE": 20,
    "TEAROFF_CANCEL": 21, "UPDATE_INFO": 22, "TRANSPORT_INFO": 23,
    "LINK_PROFILE": 24, "CLASSIC_JOB_START": 25, "CLASSIC_JOB_CANCEL": 26,
    "CLASSIC_JOB_READ": 27,
}

DEV = {
    "FAULT": 1500, "LOG": 1501, "BLE_LIMIT": 1502, "SIM": 1503,
    "STATS": 1504, "ECHO": 1505, "BUTTON": 1506, "MCP": 1510,
}


class ProtocolError(ValueError):
    pass


def lrc(data: bytes) -> int:
    return (0x100 - (sum(data) & 0xFF)) & 0xFF


def encode_frame(cmd: int, payload: bytes = b"", status: int = 0) -> bytes:
    if len(payload) > MAX_BODY:
        raise ProtocolError("frame body too large")
    head = bytearray(bytes([SOF, 0]) + struct.pack("!HHH", cmd, status, len(payload)) + b"\x00")
    head[1] = lrc(bytes(head[:1]))
    head[8] = lrc(bytes(head[:8]))
    return bytes(head) + payload + bytes([lrc(payload)])


class Frame:
    __slots__ = ("body", "status")

    def __init__(self, status: int, body: bytes):
        self.status = status
        self.body = body


class FrameDecoder:
    def __init__(self) -> None:
        self._reset()

    def _reset(self) -> None:
        self._buf = bytearray()
        self._length = 0
        self._head = (0, 0)

    def push(self, data: bytes) -> list[tuple[int, int, bytes]]:
        frames = []
        for byte in data:
            self._buf.append(byte)
            size = len(self._buf)
            if size == 1 and byte != SOF:
                self._reset()
                continue
            if size == 2 and byte != lrc(bytes(self._buf[:1])):
                self._reset()
                continue
            if size == 9:
                _, _, cmd, status, length = struct.unpack("!BBHHH", self._buf[:8])
                if length > MAX_BODY or self._buf[8] != lrc(bytes(self._buf[:8])):
                    self._reset()
                    continue
                self._length, self._head = length, (cmd, status)
            elif size > 9 and size == 10 + self._length:
                if byte != lrc(bytes(self._buf[9:9 + self._length])):
                    self._reset()
                    continue
                frames.append((*self._head, bytes(self._buf[9:9 + self._length])))
                self._reset()
        return frames


def encode_ble_request(correlation: int, operation: int, lease: int = 0,
                       argument: int = 0, body: bytes = b"") -> bytes:
    if len(body) > BLE_BODY_MAX:
        raise ProtocolError("web API body too large")
    return struct.pack("!BIBIH", BLE_VERSION, correlation, operation, lease, argument) + body


def decode_ble_reply(payload: bytes) -> tuple[int, bool, bytes]:
    if len(payload) < BLE_RESPONSE_HEADER or payload[0] != BLE_VERSION:
        raise ProtocolError("malformed web API reply")
    return payload[5] << 8 | payload[6], bool(payload[7]), payload[8:]

import json

from cu_mcp import protocol as p
from cu_mcp.errors import DeviceTimeout
from cu_mcp.link import Frame
from cu_mcp.protocol import ProtocolError


class FakeBackend:
    name = "fake"
    dev = True

    def __init__(self, dev=True):
        self.dev = dev
        self.closed = False
        self.session = 0
        self.kind = None
        self.correlation = 0
        self.slots = [[b"\x00" * 64, b""] for _ in range(8)]
        self.fault = {"drop": 0}
        self.sim = 1
        self.limit = 0
        self.mode = 1
        self._events = []
        self._emulating = False
        self.log: list[tuple[int, int]] = []
        self.slot_target = (0, 0)
        self.buffer = bytearray()
        self.total = 0

    def close(self):
        self.closed = True

    def events(self, max_items=100):
        out, self._events = self._events[:max_items], self._events[max_items:]
        return out

    # ---- direct commands ----
    def request(self, cmd, payload=b"", timeout=None):
        if self.fault.get("drop"):
            self.fault["drop"] -= 1
            raise DeviceTimeout("fake drop")
        caps = [1000, 1017, 1018, 1019, 1023, 1025, 1033, 1034, 1035, 1090]
        if self.dev:
            caps += list(p.DEV.values())
        if cmd == 1000: return Frame(0, b"\x02\x02")
        if cmd == 1001: self.mode = payload[0]; return Frame(0, b"")
        if cmd == 1002: return Frame(0, bytes([self.mode]))
        if cmd == 1017: return Frame(0, b"fake-0000")
        if cmd == 1033: return Frame(0, b"\x00")
        if cmd == 1035: return Frame(0, b"".join(c.to_bytes(2, "big") for c in caps))
        if cmd == 1018: return Frame(0, b"\x00")
        if cmd in (1019, 1023): return self._slots(cmd)
        if cmd == 1025: return Frame(0, b"\x11\xa4\x64")
        if cmd == 1034: return Frame(0, json.dumps({"animation": 1, "sleep": 30}).encode())
        if cmd == 1090: return self._envelope(payload)
        if cmd in (2036, 2037):
            if payload[:1] == b"\x01":
                return Frame(p.STATUS_SUCCESS, b"\x00\x08\x11\x22")
            return Frame(p.STATUS_SUCCESS, b"")
        if self.dev and cmd in p.DEV.values() and cmd != p.DEV["ECHO"]:
            return Frame(p.STATUS_SUCCESS, b"")
        raise ProtocolError(f"fake: unhandled command {cmd}")

    def _slots(self, cmd):
        if cmd == 1019:
            out = bytearray()
            for index, _slot in enumerate(self.slots):
                out += (0 if index in (0, 1) else 0xFFFF).to_bytes(2, "big") * 2
                out += b"\x03"
            return Frame(0, bytes(out))
        return Frame(0, b"\x03")

    # ---- web envelope ----
    def _envelope(self, request):
        if len(request) < p.BLE_REQUEST_HEADER or request[0] != p.BLE_VERSION:
            return Frame(p.STATUS_PAR_ERR, b"")
        corr = int.from_bytes(request[1:5], "big")
        op = request[5]
        lease = int.from_bytes(request[6:10], "big")
        argument = int.from_bytes(request[10:12], "big")
        body = request[12:]
        if op == p.OPERATION["HELLO"]:
            return self._reply(corr, 200, bytes([1, 4, 0, 2, 0, 15]))
        if op in (p.OPERATION["READER_SESSION"], p.OPERATION["SLOT_SESSION"]):
            if self.session: return self._reply(corr, 409)
            self.session += 1
            self.kind = "reader" if op == p.OPERATION["READER_SESSION"] else "slot"
            return self._reply(corr, 200, json.dumps({"session": self.session}).encode(), True)
        if op == p.OPERATION["END"]:
            self.session = 0
            return self._reply(corr, 200)
        if op == p.OPERATION["KEEPALIVE"]:
            return self._reply(corr, 200 if lease == self.session else 409)
        if op == p.OPERATION["COMMAND"]:
            if argument == p.DEV["ECHO"]:
                return self._reply(corr, 200, b"\x00\x00" + body)
            if argument == p.DEV["FAULT"]:
                self.fault.update(delay=body[0], status=body[1], drop=max(0, body[2] - 1),
                                  target=int.from_bytes(body[3:5], "big"),
                                  expire=int.from_bytes(body[5:7], "big"))
                self.log.append((6, body[1]))
                return self._reply(corr, 200, b"\x00\x00")
            if argument == p.DEV["SIM"]:
                self.sim = body[0]
                self.log.append((7, self.sim))
                return self._reply(corr, 200, b"\x00\x00")
            if argument == p.DEV["BLE_LIMIT"]:
                self.limit = int.from_bytes(body, "big")
                return self._reply(corr, 200, b"\x00\x00")
            if argument == p.DEV["BUTTON"]:
                return self._reply(corr, 200, b"\x00\x00")
            if argument == p.DEV["LOG"]:
                return self._reply(corr, 200, len(self.log).to_bytes(2, "big"))
            if argument == p.DEV["STATS"]:
                out = bytearray(32)
                out[15:17] = self.limit.to_bytes(2, "big")
                out[19] = self.sim
                return self._reply(corr, 200, b"\x00\x00" + bytes(out))
            if argument == 2036 or argument == 2037:
                if body[:1] == b"\x01":
                    return self._reply(corr, 200,
                                       p.STATUS_SUCCESS.to_bytes(2, "big") + b"\x00\x08\x11\x22")
                return self._reply(corr, 200, p.STATUS_SUCCESS.to_bytes(2, "big"))
            if argument == 2000:
                if self.sim == 5:
                    return self._reply(corr, 200, b"\x00\x01")
                return self._reply(corr, 200, b"\x00\x00" + b"\x04\xde\xad\xbe\xef\x04\x00\x08\x00")
            if argument == 3000:
                if self.sim == 5:
                    return self._reply(corr, 200, b"\x00\x41")
                return self._reply(corr, 200, b"\x00\x40" + b"\x00\x64\x01\x02\x03\x04\x05")
            return self._reply(corr, 409)
        if op == p.OPERATION["SLOT"]:
            hf, lf = self.slots[argument]
            out = bytearray()
            out += (0 if hf else 0xFFFF).to_bytes(2, "big")
            out += (0 if lf else 0xFFFF).to_bytes(2, "big")
            out += b"\x00\x00"
            return self._reply(corr, 200, bytes(out))
        if op == p.OPERATION["SLOT_OPEN"]:
            slot, sense = body[0], body[1]
            self.slot_target = (slot, sense)
            blob = self.slots[slot][sense]
            return self._reply(corr, 200, len(blob).to_bytes(2, "big") + (0).to_bytes(4, "big"))
        if op == p.OPERATION["SLOT_READ"]:
            offset = int.from_bytes(body[0:2], "big")
            count = int.from_bytes(body[2:4], "big")
            blob = self.slots[self.slot_target[0]][self.slot_target[1]]
            return self._reply(corr, 200, blob[offset:offset + count])
        if op == p.OPERATION["SLOT_BEGIN"]:
            self.slot_target = (body[0], body[1])
            self.total = int.from_bytes(body[2:4], "big")
            self.buffer = bytearray()
            return self._reply(corr, 200)
        if op == p.OPERATION["SLOT_WRITE"]:
            self.buffer += body[2:]
            return self._reply(corr, 200, len(self.buffer).to_bytes(2, "big"))
        if op == p.OPERATION["SLOT_COMMIT"]:
            self.slots[self.slot_target[0]][self.slot_target[1]] = bytes(self.buffer)
            return self._reply(corr, 200, b"\x00\x68")
        return self._reply(corr, 200)

    def _reply(self, corr, status, body=b"", is_json=False):
        return Frame(p.STATUS_SUCCESS,
                     bytes([1]) + corr.to_bytes(4, "big") + status.to_bytes(2, "big") +
                     bytes([1 if is_json else 0]) + body)

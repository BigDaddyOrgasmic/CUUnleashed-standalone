from __future__ import annotations

import base64
import functools
import glob
import json
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal

import anyio
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from . import protocol as p
from .browser import Browser, BrowserError
from .config import Settings
from .device import Device
from .errors import ApiError, CuError, DeviceTimeout
from .protocol import ProtocolError
from .safety import backup, guard
from .web import Serve, WebError, run_spec

RO = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)
ACT = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)
DEST = ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False)

Operation = Annotated[int | str, Field(description="Operation name or number from net/ble_api.h")]
Sense = Literal["hf", "lf"]
Slot = Annotated[int, Field(ge=0, le=7, description="slot index 0-7")]
Confirmed = Annotated[bool, Field(description="required; true repeats the call")]


@dataclass
class Context:
    settings: Settings
    device: Device
    browser: Browser | None = None
    serve: Serve | None = None
    base_url: str = ""
    sniff_cmd: int | None = None


async def _run(fn, *args):
    return await anyio.to_thread.run_sync(functools.partial(fn, *args))


def _refused(exc: ApiError) -> ToolError:
    hint = {409: "another source or an unknown lease owns the device",
            422: "the slot shape was refused"}.get(exc.status)
    message = f"device refused: HTTP {exc.status}"
    return ToolError(f"{message} — {hint}" if hint else message)


async def _api(ctx: Context, operation: int, argument: int = 0, body: bytes = b"",
               *, lease: int | None = None, timeout: float = 5.0):
    try:
        return await _run(functools.partial(ctx.device.api, operation, argument, body,
                                            lease=lease, timeout=timeout))
    except ApiError as exc:
        raise _refused(exc) from exc
    except DeviceTimeout as exc:
        raise ToolError(
            "device timed out — check the cable power or an injected dev_fault") from exc


async def _command(ctx: Context, cmd: int, payload: bytes = b"", timeout: float = 15.0):
    if not ctx.device.lease or not ctx.device.reader:
        raise ToolError("no reader session: call session_open with kind='reader' first")
    data = await _api(ctx, p.OPERATION["COMMAND"], cmd, payload, timeout=timeout)
    return int.from_bytes(data[:2], "big"), data[2:]


def _unbase64(value: str, name: str) -> bytes:
    try:
        return base64.b64decode(value, validate=True)
    except ValueError as exc:
        raise ToolError(f"{name} is not valid base64") from exc


def _operation(value: int | str) -> int:
    if isinstance(value, int):
        return value
    name = value.upper().removeprefix("BLE_API_")
    if name not in p.OPERATION:
        raise ToolError(f"unknown operation {value!r}; one of {', '.join(p.OPERATION)}")
    return p.OPERATION[name]


def _device_error(exc: Exception) -> ToolError:
    return ToolError(f"device not connected: {exc}. Call device_connect first.")


SENSE = {"hf": 0, "lf": 1}

TYPE_NAMES = {
    0: "undefined", 0xFFFF: "unset",
    100: "em410x", 101: "em410x_16", 102: "em410x_32", 103: "em410x_64",
    104: "em410x_electra", 150: "pac", 170: "viking", 180: "jablotron", 200: "hid_prox",
    201: "ioprox", 310: "idteck",
    1000: "mifare_mini", 1001: "mifare_1k", 1002: "mifare_2k", 1003: "mifare_4k",
    1100: "ntag213", 1101: "ntag215", 1102: "ntag216", 1103: "mf0icu1", 1104: "mf0icu2",
    1105: "mf0ul11", 1106: "mf0ul21", 1107: "ntag210", 1108: "ntag212",
    1300: "desfire", 1500: "slix_l", 1501: "slix", 2000: "st25tb512_at",
    3000: "hf14a_4", 3001: "seos",
}


def _outcome(output: bytes) -> None:
    if len(output) >= 2 and output[1] != p.STATUS_SUCCESS:
        raise ToolError(f"device reported failure 0x{output[1]:02x}")


def _decode_slot(raw: bytes) -> dict:
    hf_type = int.from_bytes(raw[0:2], "big")
    lf_type = int.from_bytes(raw[2:4], "big")
    enabled = raw[4] if len(raw) > 4 else 0
    at = 5

    def nick() -> str:
        nonlocal at
        if at >= len(raw):
            return ""
        length = raw[at]
        at += 1
        value = raw[at:at + length].decode("utf-8", "replace")
        at += length
        return value

    hf_nick, lf_nick = nick(), nick()
    revisions = raw[at:at + 8].ljust(8, b"\x00")
    return {
        "hf_type": hf_type, "lf_type": lf_type,
        "type": {"hf": TYPE_NAMES.get(hf_type, str(hf_type)),
                 "lf": TYPE_NAMES.get(lf_type, str(lf_type))},
        "enabled": {"hf": bool(enabled & 1), "lf": bool(enabled & 2)},
        "nick": {"hf": hf_nick, "lf": lf_nick},
        "revision": {"hf": int.from_bytes(revisions[0:4], "big"),
                     "lf": int.from_bytes(revisions[4:8], "big")},
    }


async def _slot_info(ctx: Context, slot: int) -> dict:
    raw = await _api(ctx, p.OPERATION["SLOT"], argument=slot, lease=0)
    if len(raw) < 5:
        raise ToolError("short slot reply")
    return _decode_slot(raw)


async def _dump(ctx: Context, slot: int, sense: str) -> tuple[int, bytes]:
    await _run(ctx.device.open_session, "slot")
    opened = await _api(ctx, p.OPERATION["SLOT_OPEN"], 0, bytes([slot, SENSE[sense]]))
    if len(opened) < 6:
        raise ToolError("short slot open reply")
    total = int.from_bytes(opened[:2], "big")
    revision = int.from_bytes(opened[2:6], "big")
    blob = bytearray()
    while len(blob) < total:
        count = min(512, total - len(blob))
        chunk = await _api(ctx, p.OPERATION["SLOT_READ"], 0,
                           len(blob).to_bytes(2, "big") + count.to_bytes(2, "big"))
        if not chunk:
            raise ToolError("device returned a short slot read")
        blob += chunk
    return revision, bytes(blob)


HF = {"a": 2000, "b": 2304, "v": 2300}
LF = {"em410x": 3000, "hidprox": 3002, "viking": 3004, "ioprox": 3010,
      "pac": 3014, "jablotron": 3019}
SUCCESS = {"hf": 0x00, "lf": 0x40}
NO_TAG = {"hf": 0x01, "lf": 0x41}
SETTINGS = ("animation", "press_a", "press_b", "long_a", "long_b", "sleep", "long_ms",
            "pairing")
SAK_KIND = {0x00: "type2_or_ultralight", 0x08: "mifare_classic_1k", 0x09: "mifare_classic_mini",
            0x18: "mifare_classic_4k", 0x20: "iso14443_4", 0x28: "smartcard"}
json_loads = json.loads


async def _reader_ready(ctx: Context) -> None:
    if ctx.device.lease and ctx.device.reader:
        return
    try:
        await _run(ctx.device.open_session, "reader")
    except ApiError as exc:
        raise _refused(exc) from exc


async def _try_command(ctx: Context, cmd: int, payload: bytes = b"", timeout: float = 5.0):
    try:
        return await _command(ctx, cmd, payload, timeout)
    except ToolError as exc:
        cause = exc.__cause__
        if isinstance(cause, ApiError) and cause.status in (404, 409):
            return None
        raise


def _classify_a(body: bytes) -> dict:
    length = body[0] if body else 0
    uid = body[1:1 + length]
    atqa = body[1 + length:3 + length]
    sak = body[3 + length] if len(body) > 3 + length else None
    result = {"family": "a", "status": 0, "uid": uid.hex(), "atqa": atqa.hex(),
              "data_b64": base64.b64encode(body).decode()}
    if sak is not None:
        result["sak"] = sak
        result["kind"] = SAK_KIND.get(sak, "iso14443a")
    return result


async def _search(ctx: Context, table: dict[str, int], kind: str, family: str,
                  timeout: float) -> dict:
    await _reader_ready(ctx)
    wanted = list(table) if family == "auto" else [family]
    answered = False
    last_status = None
    for name in wanted:
        reply = await _try_command(ctx, table[name], timeout=timeout)
        if reply is None:
            continue
        answered = True
        status, body = reply
        last_status = status
        if status == SUCCESS[kind]:
            if table[name] == 2000:
                return {"found": True, **_classify_a(body)}
            return {"found": True, "family": name, "status": status,
                    "data_b64": base64.b64encode(body).decode(),
                    "data_hex": body.hex()}
        if status != NO_TAG[kind]:
            raise ToolError(f"{name} scan failed with device status 0x{status:02x}")
    result = {"found": False, "family": family, "status": last_status}
    if not answered:
        result["note"] = "the firmware did not answer this family"
    return result


def _package_version(archive: Path) -> str:
    try:
        with zipfile.ZipFile(archive) as bundle:
            names = [name for name in bundle.namelist() if name.endswith("manifest.json")]
            if not names:
                return ""
            manifest = json.loads(bundle.read(names[0]))
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        return ""
    return str(manifest.get("version", "")).removeprefix("v")


async def _settle(ctx: Context) -> dict:
    for _ in range(30):
        await anyio.sleep(0.5)
        try:
            await _run(ctx.device.reopen, None)
            return await _run(ctx.device.info)
        except (CuError, ProtocolError, OSError):
            continue
    raise ToolError("device did not come back after flashing")


SIM_FAMILIES = {"off": 0, "a": 1, "b": 2, "v": 3, "em410x": 4, "empty": 5}


async def _require_dev(ctx: Context) -> None:
    if not ctx.device.capabilities:
        try:
            await _run(ctx.device.load_capabilities)
        except (CuError, ProtocolError, OSError) as exc:
            raise _device_error(exc) from exc
    if not ctx.device.dev:
        raise ToolError("this firmware has no dev commands; flash a `./dev build --dev` image")


def register(server: MCPServer, ctx: Context) -> None:
    _register_device(server, ctx)
    _register_slots(server, ctx)
    _register_rf(server, ctx)
    _register_dev(server, ctx)
    _register_web(server, ctx)


def _register_device(server: MCPServer, ctx: Context) -> None:
    @server.tool(annotations=RO, structured_output=True)
    @guard(ctx.settings)
    async def device_list() -> dict:
        """Candidate Chameleon Ultra ports, resolved by-id."""
        ports = sorted(set(glob.glob("/dev/serial/by-id/*Chameleon*") +
                           glob.glob("/dev/serial/by-id/*ChameleonUltra*")))
        return {"ports": ports, "configured": ctx.settings.port}

    @server.tool(annotations=ACT, structured_output=True)
    @guard(ctx.settings)
    async def device_connect(
        port: Annotated[str | None, Field(description="by-id path; auto when omitted")] = None,
    ) -> dict:
        """Open the port, HELLO the device and load its capabilities."""
        try:
            opened = await _run(ctx.device.reopen, port)
            info = await _run(ctx.device.info)
        except (CuError, ProtocolError, OSError) as exc:
            raise _device_error(exc) from exc
        return {"port": opened, **info}

    @server.tool(annotations=RO, structured_output=True)
    @guard(ctx.settings)
    async def device_status() -> dict:
        """Version, chip, battery, mode, session and dev-build support."""
        if ctx.device.closed:
            raise ToolError("device disconnected; call device_connect first")
        try:
            info = await _run(ctx.device.info)
        except (CuError, ProtocolError, OSError) as exc:
            raise _device_error(exc) from exc
        idle = None
        if ctx.device.lease:
            elapsed = time.monotonic() - ctx.device.last_call
            idle = max(0.0, ctx.settings.idle_disconnect_s - elapsed)
        link = getattr(ctx.device.backend, "link", None)
        return {
            **info,
            "session": {"lease": ctx.device.lease, "kind": ctx.device.kind},
            "idle_s": idle,
            "cli_present": ctx.settings.cli.is_file(),
            "port": getattr(link, "_path", "") or ctx.settings.port,
        }

    @server.tool(annotations=ACT, structured_output=True)
    @guard(ctx.settings)
    async def device_disconnect() -> dict:
        """End the session and close the port."""
        try:
            await _run(ctx.device.end)
        except (ApiError, DeviceTimeout):
            pass  # a stale lease still ends locally
        finally:
            ctx.device.lease = 0
            ctx.device.closed = True
            await _run(ctx.device.backend.close)
        return {"session": 0, "closed": True}

    @server.tool(annotations=ACT, structured_output=True)
    @guard(ctx.settings, read_only=True)
    async def device_reset() -> dict:
        """End the session, close and reopen the port."""
        try:
            opened = await _run(ctx.device.reopen, None)
            info = await _run(ctx.device.info)
        except (CuError, ProtocolError, OSError) as exc:
            raise _device_error(exc) from exc
        return {"port": opened, **info}

    @server.tool(annotations=DEST, structured_output=True)
    @guard(ctx.settings, destructive=True)
    async def device_dfu_enter(confirm: Confirmed = False) -> dict:
        """Enter the bootloader; the port disappears until the device reboots."""
        try:
            await _run(ctx.device.call, 1010)
        except DeviceTimeout:
            pass  # the reset can outrun the reply
        finally:
            try:
                await _run(ctx.device.backend.close)
            except OSError:
                pass
            ctx.device.closed = True
        return {"dfu": True, "note": "reconnect after the bootloader settles"}

    @server.tool(annotations=ACT, structured_output=True)
    @guard(ctx.settings, read_only=True)
    async def session_open(
        kind: Annotated[Literal["reader", "slot"], Field(description="reader or slot")] = "reader",
    ) -> dict:
        """Open a device lease for reader or slot operations."""
        try:
            lease = await _run(ctx.device.open_session, kind)
        except ApiError as exc:
            raise _refused(exc) from exc
        return {"session": lease, "kind": kind}

    @server.tool(annotations=ACT, structured_output=True)
    @guard(ctx.settings)
    async def session_end() -> dict:
        """End the device lease."""
        try:
            await _run(ctx.device.end)
        except (ApiError, DeviceTimeout):
            ctx.device.lease = 0
            ctx.device.kind = None
        return {"session": ctx.device.lease}

    @server.tool(annotations=ACT, structured_output=True)
    @guard(ctx.settings, read_only=True)
    async def api(
        op: Operation,
        argument: Annotated[int, Field(ge=0, le=0xFFFF, description="BE16 argument")] = 0,
        body_b64: Annotated[str, Field(description="base64 request body")] = "",
        lease: Annotated[
            int | None, Field(description="override lease; 0 outside a session")] = None,
        timeout_s: Annotated[float, Field(gt=0, description="reply timeout")] = 5.0,
    ) -> dict:
        """Raw web-service operation over the 1090 envelope."""
        data = await _api(ctx, _operation(op), argument, _unbase64(body_b64, "body_b64"),
                          lease=lease, timeout=timeout_s)
        if isinstance(data, (dict, list)):
            return {"status": 200, "body_b64": base64.b64encode(json.dumps(data).encode()).decode(),
                    "result": data}
        return {"status": 200, "body_b64": base64.b64encode(data).decode()}

    @server.tool(annotations=ACT, structured_output=True)
    @guard(ctx.settings, read_only=True)
    async def command(
        cmd: Annotated[int, Field(ge=0, le=0xFFFF, description="legacy data command")],
        body_b64: Annotated[str, Field(description="base64 request body")] = "",
        timeout_s: Annotated[float, Field(gt=0, description="reply timeout")] = 15.0,
    ) -> dict:
        """Legacy command inside a reader session; returns its status."""
        status, body = await _command(ctx, cmd, _unbase64(body_b64, "body_b64"), timeout_s)
        return {"status": status, "body_b64": base64.b64encode(body).decode()}

    @server.tool(annotations=RO, structured_output=True)
    @guard(ctx.settings)
    async def dev_events(
        max: Annotated[int, Field(ge=1, le=256, description="maximum events to drain")] = 100,
    ) -> dict:
        """Drain unsolicited 1091 events (classic job streaming)."""
        events = await _run(ctx.device.backend.events, max)
        return {"events": [{"cmd": getattr(event, "cmd", 0), "at": getattr(event, "at", 0.0),
                            "body_b64": base64.b64encode(getattr(event, "body", b"")).decode()}
                           for event in events]}


def _register_slots(server: MCPServer, ctx: Context) -> None:
    @server.tool(annotations=RO, structured_output=True)
    @guard(ctx.settings)
    async def slots() -> dict:
        """All 8 slots with types, nicknames, enable bits and revisions."""
        return {"slots": [await _slot_info(ctx, index) for index in range(8)]}

    @server.tool(annotations=RO, structured_output=True)
    @guard(ctx.settings)
    async def slot_dump(slot: Slot, sense: Sense) -> dict:
        """Base64 image blob and revision of one frequency of a slot."""
        revision, blob = await _dump(ctx, slot, sense)
        return {"slot": slot, "sense": sense, "revision": revision,
                "blob_b64": base64.b64encode(blob).decode()}

    @server.tool(annotations=DEST, structured_output=True)
    @guard(ctx.settings, destructive=True)
    async def slot_restore(
        slot: Slot,
        sense: Sense,
        blob_b64: Annotated[str, Field(description="slot image from slot_dump")],
        name: Annotated[str, Field(max_length=32, description="nickname")] = "",
        enable: Annotated[bool, Field(description="keep the frequency enabled")] = True,
        confirm: Confirmed = False,
    ) -> dict:
        """Replace one frequency: BEGIN/WRITE/COMMIT after backing up the old image."""
        blob = _unbase64(blob_b64, "blob_b64")
        if not 9 <= len(blob) <= p.MAX_BODY:
            raise ToolError("blob must be 9 bytes up to the slot image limit")
        name_bytes = name.encode()
        revision, current = await _dump(ctx, slot, sense)
        path = await backup(ctx.settings, f"slot{slot}-{sense}", current)
        await _run(ctx.device.open_session, "slot")
        await _api(ctx, p.OPERATION["SLOT_BEGIN"], 0,
                   bytes([slot, SENSE[sense]]) + len(blob).to_bytes(2, "big") +
                   revision.to_bytes(4, "big"))
        cursor = 0
        while cursor < len(blob):
            chunk = blob[cursor:cursor + 1022]
            await _api(ctx, p.OPERATION["SLOT_WRITE"], 0, cursor.to_bytes(2, "big") + chunk)
            cursor += len(chunk)
        _outcome(await _api(ctx, p.OPERATION["SLOT_COMMIT"], 0,
                            bytes([1 if enable else 0, len(name_bytes)]) + name_bytes))
        return {"slot": slot, "sense": sense, "bytes": len(blob), "revision": revision,
                "backup": path}

    @server.tool(annotations=ACT, structured_output=True)
    @guard(ctx.settings, read_only=True)
    async def slot_activate(slot: Slot) -> dict:
        """Make a slot the active emulation slot."""
        info = await _slot_info(ctx, slot)
        for sense in SENSE:
            _, blob = await _dump(ctx, slot, sense)
            await backup(ctx.settings, f"slot{slot}-{sense}", blob)
        _outcome(await _api(ctx, p.OPERATION["SLOT_ACTIVATE"], 0,
                            bytes([slot]) + info["revision"]["hf"].to_bytes(4, "big") +
                            info["revision"]["lf"].to_bytes(4, "big")))
        return {"active": slot}

    @server.tool(annotations=ACT, structured_output=True)
    @guard(ctx.settings, read_only=True)
    async def slot_nick(
        slot: Slot,
        sense: Sense,
        name: Annotated[str, Field(max_length=32, description="new nickname")],
    ) -> dict:
        """Rename one frequency of a slot."""
        name_bytes = name.encode()
        info = await _slot_info(ctx, slot)
        _, blob = await _dump(ctx, slot, sense)
        path = await backup(ctx.settings, f"slot{slot}-{sense}", blob)
        _outcome(await _api(ctx, p.OPERATION["SLOT_NICK"], 0,
                            bytes([slot, SENSE[sense]]) +
                            info["revision"][sense].to_bytes(4, "big") + name_bytes))
        return {"slot": slot, "sense": sense, "name": name, "backup": path}

    @server.tool(annotations=ACT, structured_output=True)
    @guard(ctx.settings, read_only=True)
    async def slot_enable(slot: Slot, sense: Sense, enabled: bool = True) -> dict:
        """Toggle one frequency of a slot."""
        info = await _slot_info(ctx, slot)
        _, blob = await _dump(ctx, slot, sense)
        path = await backup(ctx.settings, f"slot{slot}-{sense}", blob)
        _outcome(await _api(ctx, p.OPERATION["SLOT_ENABLE"], 0,
                            bytes([slot, SENSE[sense]]) +
                            info["revision"][sense].to_bytes(4, "big") + bytes([enabled])))
        return {"slot": slot, "sense": sense, "enabled": enabled, "backup": path}

    @server.tool(annotations=DEST, structured_output=True)
    @guard(ctx.settings, destructive=True)
    async def slot_clear(slot: Slot, sense: Sense, confirm: Confirmed = False) -> dict:
        """Clear one frequency of a slot."""
        info = await _slot_info(ctx, slot)
        _, blob = await _dump(ctx, slot, sense)
        path = await backup(ctx.settings, f"slot{slot}-{sense}", blob)
        _outcome(await _api(ctx, p.OPERATION["SLOT_CLEAR"], 0,
                            bytes([slot, SENSE[sense]]) +
                            info["revision"][sense].to_bytes(4, "big")))
        return {"slot": slot, "sense": sense, "cleared": True, "backup": path}


def _register_rf(server: MCPServer, ctx: Context) -> None:
    @server.tool(annotations=ACT, structured_output=True)
    @guard(ctx.settings, read_only=True)
    async def reader_mode(
        mode: Annotated[Literal["reader", "emulator"], Field(description="reader or emulator")],
    ) -> dict:
        """Switch device mode; any lease is ended first."""
        try:
            await _run(ctx.device.end)
            await _run(ctx.device.call, 1001, bytes([1 if mode == "reader" else 0]))
        except DeviceTimeout as exc:
            raise ToolError("device timed out switching mode") from exc
        except ApiError as exc:
            raise _refused(exc) from exc
        expected = 1 if mode == "reader" else 0
        reply = await _run(ctx.device.call, 1002)
        if not reply.body or reply.body[0] != expected:
            raise ToolError(f"mode did not stick (device reports {reply.body!r})")
        return {"mode": mode}

    @server.tool(annotations=RO, structured_output=True)
    @guard(ctx.settings)
    async def hf_search(
        family: Annotated[
            Literal["auto", "a", "b", "v"], Field(description="a, b, v or auto")] = "auto",
        timeout_s: Annotated[float, Field(gt=0, le=60, description="per-command timeout")] = 8.0,
    ) -> dict:
        """Scan for an HF tag; leaves the reader session open."""
        return await _search(ctx, HF, "hf", family, timeout_s)

    @server.tool(annotations=RO, structured_output=True)
    @guard(ctx.settings)
    async def lf_search(
        family: Annotated[
            Literal["auto", *LF], Field(description="a lucid family or auto")] = "auto",
        timeout_s: Annotated[float, Field(gt=0, le=60, description="per-command timeout")] = 8.0,
    ) -> dict:
        """Scan for an LF tag; leaves the reader session open."""
        return await _search(ctx, LF, "lf", family, timeout_s)

    @server.tool(annotations=RO, structured_output=True)
    @guard(ctx.settings)
    async def tag_detect(
        timeout_ms: Annotated[
            int, Field(ge=50, le=30000, description="per-command timeout")] = 2000,
    ) -> dict:
        """Sweep both bands and classify what answered."""
        await _reader_ready(ctx)
        for cmd in (*HF.values(), *LF.values()):
            reply = await _try_command(ctx, cmd, timeout=timeout_ms / 1000)
            if reply is None:
                continue
            status, body = reply
            if status not in (0x00, 0x40):
                continue
            if cmd == 2000:
                return _classify_a(body)
            family = next((name for name, number in (*HF.items(), *LF.items()) if number == cmd),
                          str(cmd))
            return {"family": family, "data_b64": base64.b64encode(body).decode()}
        return {"family": "none"}

    @server.tool(annotations=RO, structured_output=True)
    @guard(ctx.settings)
    async def battery() -> dict:
        """Battery voltage and percentage."""
        reply = await _run(ctx.device.call, 1025)
        body = reply.body
        return {"mv": int.from_bytes(body[0:2], "big") if len(body) >= 2 else 0,
                "percent": body[2] if len(body) >= 3 else 0}

    @server.tool(annotations=RO, structured_output=True)
    @guard(ctx.settings)
    async def settings_get() -> dict:
        """Device settings as JSON."""
        data = await _api(ctx, p.OPERATION["DEVICE"], timeout=5)
        if isinstance(data, dict) and isinstance(data.get("settings"), dict):
            return {"settings": data["settings"]}
        reply = await _run(ctx.device.call, 1034)
        body = reply.body
        try:
            return {"settings": json.loads(body)}
        except ValueError:
            pass
        keys = ("animation", "press_a", "press_b", "long_a", "long_b", "pairing")
        values = {key: body[1 + index] for index, key in enumerate(keys) if len(body) > 1 + index}
        if len(body) >= 7 + 6:
            values["pin"] = body[7:13].decode(errors="replace")
        return {"settings": values}

    @server.tool(annotations=ACT, structured_output=True)
    @guard(ctx.settings, read_only=True)
    async def settings_set(
        json: Annotated[str, Field(description='{"setting": "sleep", "value": 60}')],
    ) -> dict:
        """Write one setting; end the session first, the device refuses while busy."""
        try:
            request = json_loads(json)
        except ValueError as exc:
            raise ToolError(f"settings json: {exc}") from exc
        if not isinstance(request, dict):
            raise ToolError("settings json must be an object")
        setting = request.get("setting")
        key = request.get("key")
        if key is None:
            if setting == "pin":
                key = 8
            elif setting in SETTINGS:
                key = SETTINGS.index(setting)
            else:
                raise ToolError(f"unknown setting {setting!r}; one of {', '.join(SETTINGS)}, pin")
        if not isinstance(key, int) or not 0 <= key <= 8:
            raise ToolError("key must be 0-8")
        value = request.get("value")
        if key == 8:
            if not isinstance(value, str) or len(value) != 6 or not value.isdigit():
                raise ToolError("the pairing pin must be six digits")
            body = bytes([8, *value.encode()])
        elif key == 6:
            if not isinstance(value, int) or not 0 <= value <= 0xFFFF:
                raise ToolError("long_ms must be a number")
            body = bytes([6, value >> 8, value & 0xFF])
        else:
            if not isinstance(value, int) or not 0 <= value <= 0xFF:
                raise ToolError("value must be a number")
            body = bytes([key, value])
        _outcome(await _api(ctx, p.OPERATION["SETTINGS"], 0, body))
        return {"saved": True, "key": key, "value": value}

    @server.tool(annotations=ACT, structured_output=True)
    @guard(ctx.settings, read_only=True)
    async def sniff_start(
        band: Annotated[Literal["hf", "lf"], Field(description="hf or lf")] = "hf",
        gain: Annotated[int, Field(ge=0, le=7, description="receiver gain")] = 4,
        timeout_s: Annotated[float, Field(gt=0, le=60, description="reply timeout")] = 5.0,
    ) -> dict:
        """Start a live sniff on one band."""
        cmd = 2036 if band == "hf" else 2037
        await _reader_ready(ctx)
        reply = await _run(functools.partial(ctx.device.call, cmd, bytes([0, gain]), timeout_s))
        if reply.status != p.STATUS_SUCCESS:
            raise ToolError(f"sniff start refused: 0x{reply.status:02x}")
        ctx.sniff_cmd = cmd
        return {"sniffing": band, "gain": gain}

    @server.tool(annotations=RO, structured_output=True)
    @guard(ctx.settings)
    async def sniff_read(
        max: Annotated[int, Field(ge=1, le=65536, description="bytes to read")] = 8192,
    ) -> dict:
        """Drain one batch of sniffed frames."""
        if ctx.sniff_cmd is None:
            raise ToolError("call sniff_start first")
        reply = await _run(ctx.device.call, ctx.sniff_cmd, b"\x01")
        body = reply.body[:max]
        frames, at = 0, 0
        while at + 2 <= len(body):
            bits = int.from_bytes(body[at:at + 2], "big") & 0x7FFF
            at += 2 + (bits + 7) // 8
            frames += 1
        return {"status": reply.status, "frames": frames,
                "data_b64": base64.b64encode(body).decode()}

    @server.tool(annotations=ACT, structured_output=True)
    @guard(ctx.settings, read_only=True)
    async def sniff_stop() -> dict:
        """Stop the live sniff."""
        if ctx.sniff_cmd is not None:
            await _run(ctx.device.call, ctx.sniff_cmd, b"\x02")
            ctx.sniff_cmd = None
        return {"sniffing": None}

    @server.tool(annotations=DEST, structured_output=True)
    @guard(ctx.settings, destructive=True)
    async def flash(
        zip: Annotated[str, Field(description="app package zip")],
        confirm: Confirmed = False,
        timeout_s: Annotated[int, Field(gt=0, le=900, description="flash timeout")] = 300,
    ) -> dict:
        """Flash a package with the CLI, then verify the running version."""
        cli = ctx.settings.cli
        if not cli.is_file():
            raise ToolError(f"CLI missing at {cli}; run ./dev build cli once")
        archive = Path(zip)
        if not archive.is_absolute():
            archive = p.ROOT / archive
        if not archive.is_file():
            raise ToolError(f"no package at {archive}")
        expected = _package_version(archive)
        await _run(ctx.device.end)
        await _run(ctx.device.backend.close)
        command = [str(cli), "flash", str(archive), "--yes", "--port", ctx.settings.port]
        with anyio.fail_after(timeout_s):
            done = await anyio.run_process(command, check=False)
        if done.returncode != 0:
            raise ToolError(f"flash failed ({done.returncode}): "
                            f"{done.stderr.decode(errors='replace')[-400:]}")
        info = await _settle(ctx)
        prefix = f"{info['version']}"
        if expected and not expected.startswith(prefix):
            raised = ToolError(f"device reports {prefix}, package is {expected}")
            raised.args = (f"{raised.args[0]} — flash again or roll back",)
            raise raised
        return {"flashed": True, "version": info["version"], "port": ctx.settings.port}


def _register_dev(server: MCPServer, ctx: Context) -> None:
    @server.tool(annotations=RO, structured_output=True)
    @guard(ctx.settings)
    async def dev_status() -> dict:
        """Fault profile, sim family, link limit, reset reason and log count."""
        await _require_dev(ctx)
        _status, body = await _command(ctx, p.DEV["STATS"])
        body = body.ljust(32, b"\x00")
        return {"reset": int.from_bytes(body[0:4], "big"),
                "uptime_ticks": int.from_bytes(body[4:8], "big"),
                "delay_ms": body[8], "status": body[9], "drop": body[10],
                "target": int.from_bytes(body[11:13], "big"),
                "expire_ms": int.from_bytes(body[13:15], "big"),
                "limit": int.from_bytes(body[15:17], "big"),
                "log_count": int.from_bytes(body[17:19], "big"), "sim": body[19]}

    @server.tool(annotations=RO, structured_output=True)
    @guard(ctx.settings)
    async def dev_log() -> dict:
        """Read and clear the firmware event ring."""
        await _require_dev(ctx)
        _, body = await _command(ctx, p.DEV["LOG"])
        count = int.from_bytes(body[:2], "big") if len(body) >= 2 else 0
        entries = []
        for index in range(count):
            at = 2 + index * 8
            if at + 8 > len(body):
                break
            entries.append({"uptime_ms": int.from_bytes(body[at:at + 4], "big"),
                            "category": body[at + 4], "code": body[at + 5]})
        return {"count": count, "entries": entries}

    @server.tool(annotations=ACT, structured_output=True)
    @guard(ctx.settings, read_only=True)
    async def dev_fault(
        delay_ms: Annotated[int, Field(ge=0, le=255, description="reply delay in ms")] = 0,
        status: Annotated[int, Field(ge=0, le=255, description="reply status override")] = 0,
        drop: Annotated[
            int, Field(ge=0, le=255, description="replies to drop, this one included")] = 0,
        target: Annotated[int, Field(ge=0, le=0xFFFF, description="only this command; 0 all")] = 0,
        expire_ms: Annotated[int, Field(ge=0, le=0xFFFF, description="expiry; 0 never")] = 0,
    ) -> dict:
        """Inject reply delay, status and drops."""
        await _require_dev(ctx)
        body = bytes([delay_ms, status, drop]) + target.to_bytes(2, "big") + \
            expire_ms.to_bytes(2, "big") + b"\x00"
        try:
            await _command(ctx, p.DEV["FAULT"], body, timeout=1 if drop > 1 else 15)
        except ToolError as exc:
            if "timed out" not in str(exc):
                raise
            # A fault that drops its own reply still armed.
            return {"delay_ms": delay_ms, "status": status, "drop": drop, "target": target,
                    "expire_ms": expire_ms, "own_reply_dropped": True}
        return {"delay_ms": delay_ms, "status": status, "drop": drop, "target": target,
                "expire_ms": expire_ms}

    @server.tool(annotations=ACT, structured_output=True)
    @guard(ctx.settings, read_only=True)
    async def dev_sim(
        family: Annotated[Literal["off", "a", "b", "v", "em410x", "empty"],
                          Field(description="canned reader fixture")],
    ) -> dict:
        """Serve canned reader fixtures for one family."""
        await _require_dev(ctx)
        value = SIM_FAMILIES[family]
        await _command(ctx, p.DEV["SIM"], bytes([value]))
        return {"sim": family, "family": value}

    @server.tool(annotations=ACT, structured_output=True)
    @guard(ctx.settings, read_only=True)
    async def dev_ble_limit(
        limit: Annotated[int, Field(ge=0, le=512, description="NUS payload limit; 0 auto")] = 0,
    ) -> dict:
        """Override the BLE payload limit."""
        await _require_dev(ctx)
        if limit and not 20 <= limit <= 512:
            raise ToolError("limit must be 0 (auto) or 20-512")
        await _command(ctx, p.DEV["BLE_LIMIT"], limit.to_bytes(2, "big"))
        return {"limit": limit}

    @server.tool(annotations=ACT, structured_output=True)
    @guard(ctx.settings, read_only=True)
    async def dev_button(
        index: Annotated[int, Field(ge=0, le=6, description="button function index")],
    ) -> dict:
        """Run a button function."""
        await _require_dev(ctx)
        await _command(ctx, p.DEV["BUTTON"], bytes([index]))
        return {"button": index}

    @server.tool(annotations=RO, structured_output=True)
    @guard(ctx.settings)
    async def dev_echo(
        payload_b64: Annotated[str, Field(description="up to 272 bytes of base64")],
    ) -> dict:
        """Reflected payload for fragment tests."""
        await _require_dev(ctx)
        payload = _unbase64(payload_b64, "payload_b64")
        if len(payload) > 272:
            raise ToolError("payload is over 272 bytes")
        status, body = await _command(ctx, p.DEV["ECHO"], payload)
        return {"status": status, "body_b64": base64.b64encode(body).decode()}

    @server.tool(annotations=RO, structured_output=True)
    @guard(ctx.settings)
    async def dev_mcp(
        method: Annotated[str, Field(description="JSON-RPC method, e.g. tools/list")],
        params: Annotated[dict | None, Field(description="JSON-RPC params")] = None,
    ) -> dict:
        """Device-side JSON-RPC endpoint (Phase 7 firmware)."""
        await _require_dev(ctx)
        request = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}})
        status, body = await _command(ctx, p.DEV["MCP"], request.encode())
        try:
            return {"status": status, "result": json.loads(body)}
        except ValueError:
            return {"status": status, "body_b64": base64.b64encode(body).decode()}


def _register_web(server: MCPServer, ctx: Context) -> None:
    @server.tool(annotations=ACT, structured_output=True)
    @guard(ctx.settings)
    async def web_serve(
        port: Annotated[int, Field(ge=0, le=65535, description="0 picks a free port")] = 0,
    ) -> dict:
        """Serve the built site on localhost."""
        if ctx.serve is None:
            ctx.serve = Serve(ctx.settings, port)
        try:
            ctx.base_url = await ctx.serve.start()
        except WebError as exc:
            raise ToolError(str(exc)) from exc
        return {"url": ctx.base_url}

    @server.tool(annotations=ACT, structured_output=True)
    @guard(ctx.settings)
    async def web_stop() -> dict:
        """Stop the site server."""
        if ctx.serve is not None:
            await ctx.serve.stop()
            ctx.serve = None
        ctx.base_url = ""
        return {"serving": False}

    @server.tool(annotations=ACT, structured_output=True)
    @guard(ctx.settings, read_only=True)
    async def web_open(
        route: Annotated[str, Field(description="route under the served site, e.g. #device")] = "/",
    ) -> dict:
        """Open Chromium with the physical Bluetooth chooser automated."""
        if not ctx.base_url:
            raise ToolError("call web_serve first")
        ctx.browser = ctx.browser or Browser(ctx.settings)
        try:
            await ctx.browser.start()
        except BrowserError as exc:
            raise ToolError(str(exc)) from exc
        url = route if route.startswith(("http://", "https://")) else \
            f"{ctx.base_url}/{route.lstrip('/')}"
        await ctx.browser.navigate(url)
        return {"url": url}

    @server.tool(annotations=ACT, structured_output=True)
    @guard(ctx.settings)
    async def web_close() -> dict:
        """Close the Chromium this server started."""
        browser, ctx.browser = ctx.browser, None
        if browser is not None:
            await browser.stop()
        return {"open": False}

    @server.tool(annotations=ACT, structured_output=True)
    @guard(ctx.settings, read_only=True)
    async def web_cdp(
        method: Annotated[str, Field(description="CDP method on the page target")],
        params: Annotated[dict | None, Field(description="CDP parameters")] = None,
    ) -> dict:
        """Raw CDP call on the page target."""
        if ctx.browser is None:
            raise ToolError("call web_open first")
        try:
            return {"result": await ctx.browser.cdp(method, params)}
        except BrowserError as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(annotations=RO, structured_output=True)
    @guard(ctx.settings)
    async def web_screenshot(
        path: Annotated[
            str | None, Field(description="PNG path under the cache when omitted")] = None,
    ) -> dict:
        """Screenshot the page."""
        if ctx.browser is None:
            raise ToolError("call web_open first")
        target = ctx.settings.cache / "shots" / f"{int(time.time())}.png" if path is None else \
            ctx.settings.cache / path
        try:
            await ctx.browser.screenshot(target)
        except BrowserError as exc:
            raise ToolError(str(exc)) from exc
        return {"path": str(target)}

    @server.tool(annotations=ACT, structured_output=True)
    @guard(ctx.settings)
    async def web_spec(
        spec: Annotated[str, Field(description="hardware spec file under tests/hardware")],
        env: Annotated[dict | None, Field(description="extra environment for Playwright")] = None,
        timeout_s: Annotated[int, Field(gt=0, le=900, description="run timeout")] = 180,
    ) -> dict:
        """Run one Playwright hardware spec against the served site."""
        if not ctx.base_url:
            raise ToolError("call web_serve first")
        try:
            return await run_spec(ctx.settings, ctx.base_url, spec, env, timeout_s)
        except WebError as exc:
            raise ToolError(str(exc)) from exc

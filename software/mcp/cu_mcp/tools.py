from __future__ import annotations

import base64
import functools
import glob
import json
import time
from dataclasses import dataclass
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
        raise ToolError("device timed out — check the cable power or an injected dev_fault") from exc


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
            idle = max(0.0, ctx.settings.idle_disconnect_s - (time.monotonic() - ctx.device.last_call))
        return {
            **info,
            "session": {"lease": ctx.device.lease, "kind": ctx.device.kind},
            "idle_s": idle,
            "cli_present": ctx.settings.cli.is_file(),
            "port": ctx.settings.port,
        }

    @server.tool(annotations=ACT, structured_output=True)
    @guard(ctx.settings)
    async def device_disconnect() -> dict:
        """End the session and close the port."""
        try:
            await _run(ctx.device.end)
        finally:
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
        except DeviceTimeout:
            ctx.device.lease = 0
        return {"session": ctx.device.lease}

    @server.tool(annotations=ACT, structured_output=True)
    @guard(ctx.settings, read_only=True)
    async def api(
        op: Operation,
        argument: Annotated[int, Field(ge=0, le=0xFFFF, description="BE16 argument")] = 0,
        body_b64: Annotated[str, Field(description="base64 request body")] = "",
        lease: Annotated[int | None, Field(description="override lease; 0 outside a session")] = None,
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
    pass


def _register_dev(server: MCPServer, ctx: Context) -> None:
    pass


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
        path: Annotated[str | None, Field(description="PNG path under the cache when omitted")] = None,
    ) -> dict:
        """Screenshot the page."""
        if ctx.browser is None:
            raise ToolError("call web_open first")
        target = ctx.settings.cache / "shots" / f"{int(time.time())}.png" if path is None else \
            ctx.settings.cache / path
        await ctx.browser.screenshot(target)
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

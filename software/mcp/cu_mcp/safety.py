from __future__ import annotations

import functools
import inspect
import json
import time

import anyio
from mcp.server.mcpserver.exceptions import ToolError

from .config import Settings


def journal(settings: Settings, name: str, args: dict, started: float, outcome: str) -> None:
    line = json.dumps({"at": time.time(), "tool": name, "args": args,
                       "ms": round((time.monotonic() - started) * 1000), "outcome": outcome})
    with (settings.cache / "journal.jsonl").open("a") as handle:
        handle.write(line + "\n")


def guard(settings: Settings, *, read_only: bool = False, destructive: bool = False):
    def wrap(fn):
        signature = inspect.signature(fn)

        @functools.wraps(fn)
        async def inner(*args, **kwargs):
            started = time.monotonic()
            if destructive:
                bound = signature.bind_partial(*args, **kwargs)
                if not bound.arguments.get("confirm", False):
                    raise ToolError(f"{fn.__name__} changes the device; repeat with confirm=true")
            if read_only and settings.read_only:
                raise ToolError("Read-only (CU_MCP_READ_ONLY): unset it and restart to allow this")
            try:
                result = await fn(*args, **kwargs)
            except Exception as exc:
                journal(settings, fn.__name__, kwargs, started, f"error: {exc}")
                raise
            journal(settings, fn.__name__, kwargs, started, "ok")
            return result
        return inner
    return wrap


async def backup(settings: Settings, name: str, blob: bytes) -> str:
    path = settings.cache / "backups" / f"{int(time.time())}-{name}.bin"
    await anyio.to_thread.run_sync(path.write_bytes, blob)
    return str(path)

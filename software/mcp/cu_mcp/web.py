"""Built-site server and Playwright spec runner for the browser tools."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import anyio
import anyio.abc

from .config import Settings
from .errors import CuError


class WebError(CuError):
    pass


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Serve:
    """`software/web/tests/serve.py` as a managed child process."""

    def __init__(self, settings: Settings, port: int = 0) -> None:
        self.settings = settings
        self.requested = port
        self.port = port
        self.url = ""
        self.process: anyio.abc.Process | None = None

    async def start(self) -> str:
        if self.process is not None:
            return self.url
        root = self.settings.cache.parent.parent
        site = self.settings.site
        if not site.is_dir():
            raise WebError(f"no built site at {site}; run ./dev build first")
        self.port = self.requested or _free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self.process = await anyio.open_process(
            [sys.executable, str(root / "software/web/tests/serve.py"), "--port", str(self.port)],
            cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(200):
            if self.process.returncode is not None:
                raise WebError(f"serve.py exited with {self.process.returncode}")
            try:
                await anyio.to_thread.run_sync(self._probe, self.url + "/")
                return self.url
            except OSError:
                await anyio.sleep(0.05)
        raise WebError(f"{self.url} never answered")

    @staticmethod
    def _probe(url: str) -> None:
        with urllib.request.urlopen(url, timeout=5) as reply:
            if reply.status != 200:
                raise OSError(reply.status)

    async def stop(self) -> None:
        process, self.process = self.process, None
        if process is None or process.returncode is not None:
            return
        process.terminate()
        with anyio.move_on_after(5):
            await process.wait()


async def run_spec(settings: Settings, base_url: str, spec: str,
                   env: dict[str, str] | None = None, timeout_s: int = 180) -> dict:
    root = settings.cache.parent.parent
    web = root / "software/web"
    node = shutil.which("node")
    if node is None:
        raise WebError("node is not installed")
    reports = settings.cache / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    report = reports / f"{int(time.time())}.json"
    command = [node, str(web / "node_modules/.bin/playwright"), "test",
               "--config", "playwright.mcp.config.mjs", spec, "--reporter=json"]
    child_env = os.environ | {"CU_MCP_BASE_URL": base_url} | (env or {})
    with anyio.fail_after(timeout_s):
        done = await anyio.run_process(command, cwd=str(web), env=child_env,
                                       check=False, stdout=subprocess.PIPE,
                                       stderr=subprocess.STDOUT)
    text = done.stdout.decode(errors="replace")
    report.write_text(text)
    return {"report": str(report), "exit": done.returncode,
            "failed": _failed_titles(text), "passed": done.returncode == 0}


def _failed_titles(payload: str) -> list[str]:
    start = payload.find("{")
    if start < 0:
        return [line for line in payload.splitlines() if line.strip()][-5:]
    try:
        report = json.loads(payload[start:])
    except json.JSONDecodeError:
        return []
    titles: list[str] = []

    def walk(node) -> None:
        if isinstance(node, dict):
            if node.get("status") in ("failed", "timedOut") and node.get("title"):
                titles.append(node["title"])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(report)
    return titles


def built_site(settings: Settings) -> Path:
    return settings.site

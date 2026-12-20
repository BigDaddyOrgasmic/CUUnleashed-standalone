"""Chromium over CDP with the physical Bluetooth chooser automated."""

from __future__ import annotations

import asyncio
import base64
import glob
import json
import logging
import os
import shutil
import subprocess
import urllib.request
from pathlib import Path

import anyio
import websockets

from .config import Settings
from .errors import CuError

# The page has to advertise Web Bluetooth; DeviceAccess then answers the chooser
# without a human, so a spec can connect to the one attached Ultra.
FEATURES = "--enable-features=WebBluetooth,WebBluetoothNewPermissionsBackend"

log = logging.getLogger("cu_mcp.browser")


class BrowserError(CuError):
    pass


def find_chrome(settings: Settings) -> str:
    if settings.chrome:
        return settings.chrome
    if os.environ.get("CU_MCP_CHROME"):
        return os.environ["CU_MCP_CHROME"]
    web = settings.cache.parent.parent / "web"
    node = shutil.which("node")
    if node and web.is_dir():
        try:
            done = subprocess.run(
                [node, "-e", ("const {chromium}=require('playwright-core');"
                              "console.log(chromium.executablePath())")],
                cwd=web, check=True, capture_output=True, text=True, timeout=30)
            candidate = done.stdout.strip().splitlines()[-1] if done.stdout.strip() else ""
            if candidate and Path(candidate).is_file():
                return candidate
        except (OSError, subprocess.SubprocessError):
            pass
    for pattern in ("/opt/playwright/chromium-*/chrome-linux*/chrome",
                    str(Path.home() / ".cache/ms-playwright/chromium-*/chrome-linux*/chrome"),
                    "/usr/bin/chromium", "/usr/bin/chromium-browser", "/usr/bin/google-chrome"):
        for candidate in sorted(glob.glob(pattern), reverse=True):
            if Path(candidate).is_file():
                return candidate
    raise BrowserError(
        "no Chromium found; run `playwright install chromium` in software/web or set CU_MCP_CHROME")


class Browser:
    """One Chromium, one page target, chooser prompts answered automatically."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.profile = settings.cache / "chrome"
        self._process = None
        self._port = 0
        self._ws_url = ""
        self._page: str | None = None
        self._page_ws = None
        self._reader: asyncio.Task | None = None
        self._ids = 0
        self._waiting: dict[int, asyncio.Future] = {}
        self._send_lock = asyncio.Lock()
        self._prompted: list[str] = []
        self._selected: set[str] = set()

    async def start(self) -> Browser:
        if self._process is not None:
            return self
        for attempt in range(2):
            try:
                return await self._launch()
            except BrowserError:
                if attempt:
                    raise
                await self.stop()
        raise BrowserError("unreachable")

    async def _launch(self) -> Browser:
        chrome = find_chrome(self.settings)
        self.profile.mkdir(parents=True, exist_ok=True)
        for stale in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
            (self.profile / stale).unlink(missing_ok=True)
        active = self.profile / "DevToolsActivePort"
        active.unlink(missing_ok=True)
        headed = os.environ.get("CU_MCP_HEADED", "").strip().lower()
        headless = headed not in ("1", "true", "yes", "on")
        extra = ["--headless=new"] if headless else []
        if os.geteuid() == 0:
            extra.append("--no-sandbox")
        self._process = await anyio.open_process([
            chrome, "--remote-debugging-port=0", f"--user-data-dir={self.profile}",
            "--no-first-run", "--no-default-browser-check", "--disable-background-networking",
            *extra, FEATURES, "about:blank",
        ])
        for _ in range(400):
            if active.exists():
                break
            await asyncio.sleep(0.05)
        else:
            raise BrowserError(f"Chromium did not open a debugging port (profile {self.profile})")
        lines = active.read_text().splitlines()
        self._port = int(lines[0])
        path = lines[1] if len(lines) > 1 else "/devtools/browser"
        self._ws_url = f"ws://127.0.0.1:{self._port}{path}"
        return self

    async def stop(self) -> None:
        if self._reader is not None:
            self._reader.cancel()
        if self._page_ws is not None:
            await self._page_ws.close()
            self._page_ws = None
        process, self._process = self._process, None
        if process is not None:
            process.terminate()
            with anyio.move_on_after(5):
                await process.wait()

    async def _call(self, ws, method: str, params: dict | None = None):
        self._ids += 1
        message_id = self._ids
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self._waiting[message_id] = future
        async with self._send_lock:
            await ws.send(json.dumps({"id": message_id, "method": method,
                                      "params": params or {}}))
        try:
            return await asyncio.wait_for(future, 30)
        finally:
            self._waiting.pop(message_id, None)

    async def _drain(self, ws) -> None:
        async for raw in ws:
            message = json.loads(raw)
            message_id = message.get("id")
            if message_id and message_id in self._waiting:
                pending = self._waiting[message_id]
                if not pending.done():
                    pending.set_result(message)
                continue
            if message.get("method") == "DeviceAccess.deviceRequestPrompted":
                await self._choose(ws, message["params"])

    async def _choose(self, ws, params: dict) -> None:
        prompt = params.get("id")
        devices = params.get("devices") or []
        self._prompted.append(prompt)
        log.info("chooser prompt %s: %s", prompt,
                 [(device.get("name"), device.get("id")) for device in devices])
        if prompt in self._selected:
            return
        matches = [device for device in devices
                   if not device.get("name") or device.get("name", "").startswith("CU-")
                   or "ChameleonUltra" in device.get("name", "")]
        if len(matches) != 1:
            log.info("chooser: %d matching of %d offered, leaving it", len(matches), len(devices))
            return
        self._selected.add(prompt)
        log.info("chooser: selecting %s", matches[0].get("id"))
        await ws.send(json.dumps({"id": self._ids, "method": "DeviceAccess.selectPrompt",
                                  "params": {"id": prompt, "deviceId": matches[0]["id"]}}))

    async def page(self) -> str:
        if self._page is None:
            self._page = await self._create_target()
        return self._page

    async def _create_target(self) -> str:
        listing = await anyio.to_thread.run_sync(self._list_targets)
        pages = [t for t in listing if t.get("type") == "page"]
        if pages:
            await self._attach(pages[0]["webSocketDebuggerUrl"])
            return pages[0]["id"]
        reply = await self._browser_call("Target.createTarget", {"url": "about:blank"})
        target = reply["result"]["targetId"]
        listing = await anyio.to_thread.run_sync(self._list_targets)
        for entry in listing:
            if entry.get("id") == target:
                await self._attach(entry["webSocketDebuggerUrl"])
                return target
        raise BrowserError("Chromium did not expose the page target")

    def _list_targets(self) -> list[dict]:
        with urllib.request.urlopen(f"http://127.0.0.1:{self._port}/json/list", timeout=10) as r:
            return json.loads(r.read())

    async def _browser_call(self, method: str, params: dict | None = None):
        async with websockets.connect(self._ws_url) as ws:
            self._ids += 1
            await ws.send(json.dumps({"id": self._ids, "method": method, "params": params or {}}))
            while True:
                message = json.loads(await ws.recv())
                if message.get("id") == self._ids:
                    return message

    async def _attach(self, url: str) -> None:
        self._page_ws = await websockets.connect(url)
        self._reader = asyncio.create_task(self._drain(self._page_ws))
        await self._call(self._page_ws, "DeviceAccess.enable")
        await self._call(self._page_ws, "Page.enable")
        await self._call(self._page_ws, "Runtime.enable")

    async def cdp(self, method: str, params: dict | None = None):
        await self.page()
        reply = await self._call(self._page_ws, method, params)
        if "error" in reply:
            raise BrowserError(f"{method}: {reply['error'].get('message')}")
        return reply.get("result", {})

    async def navigate(self, url: str) -> None:
        await self.cdp("Page.navigate", {"url": url})

    async def evaluate(self, expression: str):
        result = await self.cdp("Runtime.evaluate",
                                {"expression": expression, "awaitPromise": True,
                                 "returnByValue": True})
        return result.get("result", {}).get("value")

    async def screenshot(self, path: Path) -> Path:
        await self.page()
        await self.cdp("Page.bringToFront")
        shot = await self.cdp("Page.captureScreenshot", {"format": "png"})
        path.parent.mkdir(parents=True, exist_ok=True)
        await anyio.to_thread.run_sync(path.write_bytes, base64.b64decode(shot["data"]))
        return path

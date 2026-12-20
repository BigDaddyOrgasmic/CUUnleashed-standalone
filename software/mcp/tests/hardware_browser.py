"""Browser proof over the USB path, through the MCP client.

The served site talks HTTP to the Ultra's usbnet origin, so this needs no
Bluetooth. Run from software/mcp with the device attached:
  PYTHONPATH= .venv/bin/python tests/hardware_browser.py
"""

import sys

import anyio
from mcp import Client, StdioServerParameters

HERE = __file__.rsplit("/", 1)[0]
SERVER = f"{HERE}/../.venv/bin/cu-mcp"


async def evaluate(client, expression: str) -> str:
    result = await client.call_tool("web_cdp", {
        "method": "Runtime.evaluate",
        "params": {"expression": expression, "returnByValue": True, "awaitPromise": True}})
    payload = (result.structured_content or {}).get("result", {})
    return payload.get("result", {}).get("value") or ""


async def main() -> int:
    params = StdioServerParameters(command=SERVER, env={"CU_MCP_PORT": "/dev/ttyACM0",
                                                       "PATH": "/usr/bin:/bin"})
    async with Client(params) as client:
        await client.call_tool("web_serve", {})
        await client.call_tool("web_open", {"route": "/#device"})
        await anyio.sleep(3)
        state = ""
        for _ in range(20):
            state = await evaluate(client, "JSON.stringify({s: document.querySelector"
                                                "('#connection-card').dataset.state,"
                                                " t: document.querySelector('#connection-title')"
                                                ".textContent})")
            if '"s":"connected"' in state:
                break
            await anyio.sleep(1)
        else:
            raise AssertionError(f"device view never connected: {state}")
        assert "Chameleon Ultra" in state, state
        shot = (await client.call_tool("web_screenshot", {})).structured_content
        print("PASS device view connected", state)
        print("shot", shot["path"])
        await client.call_tool("web_close", {})
        await client.call_tool("web_stop", {})
    return 0


if __name__ == "__main__":
    try:
        sys.exit(anyio.run(main))
    except AssertionError as error:
        print(f"FAIL {error}")
        sys.exit(1)

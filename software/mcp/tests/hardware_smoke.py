"""Live smoke against a flashed dev build, through the MCP client.

Run from software/mcp with the device attached and the idle timeout at 60:
  PYTHONPATH= .venv/bin/python tests/hardware_smoke.py
"""

import os
import sys
from pathlib import Path

import anyio

from mcp import Client, StdioServerParameters
from mcp.types import TextContent

HERE = Path(__file__).resolve().parent
SERVER = os.environ.get("CU_MCP_CMD", str(HERE.parent / ".venv/bin/cu-mcp"))
PORT = os.environ.get(
    "CU_MCP_PORT",
    "/dev/serial/by-id/usb-Proxgrind_ChameleonUltra:_hw_v1__fw_v514_D568AE5533CD-if02",
)


def pass_(label: str) -> None:
    print(f"PASS {label}")


def text(result) -> str:
    return "".join(block.text for block in result.content if isinstance(block, TextContent))


async def main() -> int:
    params = StdioServerParameters(
        command=SERVER,
        env={"CU_MCP_PORT": PORT, "CU_MCP_IDLE_DISCONNECT_S": "60", "PATH": os.environ["PATH"]},
    )
    async with Client(params, raise_exceptions=True) as client:
        status = (await client.call_tool("device_connect", {})).structured
        assert status["dev"] is True, status
        pass_("connect reports dev firmware")

        await client.call_tool("session_open", {"kind": "reader"})
        await client.call_tool("dev_sim", {"family": "a"})
        found = (await client.call_tool("hf_search", {"family": "a"})).structured
        assert "DEADBEEF" in found["data_b64"] or "deadbeef" in found["data_b64"].lower(), found
        pass_("simulated NFC-A answers hf_search")

        hello = (await client.call_tool("api", {"op": 0, "lease": 0})).structured
        assert hello["body_b64"].startswith("A"), hello
        pass_("hello returns protocol version 1")

        await client.call_tool("dev_fault", {"drop": 2})
        try:
            await client.call_tool("api", {"op": 3, "lease": 0, "timeout_s": 1})
        except Exception:  # noqa: BLE001 - any error is the point
            pass_("a dropped reply times out")
        else:
            raise AssertionError("drop=2 did not consume the reply")
        await client.call_tool("api", {"op": 3, "lease": 0})
        pass_("the service answers again")

        await client.call_tool("dev_sim", {"family": "off"})
        await client.call_tool("session_end", {})
        pass_("session ends")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(anyio.run(main))
    except AssertionError as error:
        print(f"FAIL {error}")
        sys.exit(1)

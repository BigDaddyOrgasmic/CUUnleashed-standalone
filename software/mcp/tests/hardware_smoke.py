"""Live smoke against a flashed dev build, through the MCP client.

Run from software/mcp with the device attached:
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
    print(f"PASS {label}", flush=True)


def text(result) -> str:
    return "".join(block.text for block in result.content if isinstance(block, TextContent))


def structured(result) -> dict:
    assert not result.is_error, text(result)
    assert result.structured_content is not None, text(result)
    return result.structured_content


async def open_reader(client) -> None:
    """A previous run's lease can outlive its process for up to 30 s."""
    for _ in range(40):
        result = await client.call_tool("session_open", {"kind": "reader"})
        if not result.is_error:
            return
        if "409" not in text(result):
            raise AssertionError(text(result))
        await anyio.sleep(1)
    raise AssertionError("device stayed owned by another source")


async def main() -> int:
    params = StdioServerParameters(
        command=SERVER,
        env={"CU_MCP_PORT": PORT, "CU_MCP_IDLE_DISCONNECT_S": "60", "PATH": os.environ["PATH"]},
    )
    async with Client(params) as client:
        status = structured(await client.call_tool("device_connect", {}))
        assert status["dev"] is True, status
        pass_("connect reports dev firmware")

        await open_reader(client)
        pass_("reader session opened")

        structured(await client.call_tool("dev_sim", {"family": "a"}))
        found = structured(await client.call_tool("hf_search", {"family": "a"}))
        assert found["uid"] == "deadbeef", found
        pass_("simulated NFC-A answers hf_search")

        hello = structured(await client.call_tool("api", {"op": 0, "lease": 0}))
        assert hello["body_b64"].startswith("A"), hello
        pass_("hello returns protocol version 1")

        structured(await client.call_tool("dev_fault", {"drop": 3}))
        # The fault acknowledgement is itself the first dropped reply.
        first = await client.call_tool("api", {"op": 3, "lease": 0, "timeout_s": 1})
        assert first.is_error or "timed out" in text(first), first
        pass_("a dropped reply times out")
        structured(await client.call_tool("api", {"op": 3, "lease": 0, "timeout_s": 5}))
        pass_("the service answers again")

        structured(await client.call_tool("dev_sim", {"family": "off"}))
        await client.call_tool("session_end", {})
        pass_("session ends")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(anyio.run(main))
    except AssertionError as error:
        print(f"FAIL {error}")
        sys.exit(1)

import base64

import pytest
from mcp import Client

from cu_mcp.config import Settings
from cu_mcp.protocol import ProtocolError
from cu_mcp.server import create_server
from tests.fixtures.fake_device import FakeBackend


class DeadBackend(FakeBackend):
    def request(self, cmd, payload=b"", timeout=None):
        raise ProtocolError("no device")


def text(result) -> str:
    return "".join(block.text for block in result.content)


async def call(client, name, **arguments):
    return await client.call_tool(name, arguments)


@pytest.mark.anyio
async def test_device_status_without_a_device_is_clear(tmp_path):
    server = create_server(Settings(cache=tmp_path), DeadBackend())
    async with Client(server) as client:
        result = await call(client, "device_status")
    assert result.is_error
    assert "device not connected" in text(result)


@pytest.mark.anyio
async def test_command_without_a_session_raises(tmp_path):
    server = create_server(Settings(cache=tmp_path), FakeBackend())
    async with Client(server) as client:
        result = await call(client, "command", cmd=1000)
    assert result.is_error
    assert "reader session" in text(result)


@pytest.mark.anyio
async def test_api_decodes_base64(tmp_path):
    server = create_server(Settings(cache=tmp_path), FakeBackend())
    async with Client(server) as client:
        await call(client, "session_open", kind="reader")
        result = await call(client, "api", op="COMMAND", argument=1505,
                            body_b64=base64.b64encode(b"abc").decode())
    assert not result.is_error, text(result)
    assert base64.b64decode(result.structured_content["body_b64"]) == b"\x00\x00abc"


@pytest.mark.anyio
async def test_read_only_blocks_session_open(tmp_path):
    server = create_server(Settings(cache=tmp_path, read_only=True), FakeBackend())
    async with Client(server) as client:
        result = await call(client, "session_open", kind="reader")
    assert result.is_error
    assert "Read-only" in text(result)

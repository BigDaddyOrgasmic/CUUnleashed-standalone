import base64

import pytest
from mcp import Client

from cu_mcp.config import Settings
from cu_mcp.server import create_server
from tests.fixtures.fake_device import FakeBackend


def text(result) -> str:
    return "".join(block.text for block in result.content)


async def call(client, tool, **arguments):
    return await client.call_tool(tool, arguments)


@pytest.fixture
def backend():
    return FakeBackend()


@pytest.mark.anyio
async def test_dev_sim_drives_hf_search(tmp_path, backend):
    server = create_server(Settings(cache=tmp_path), backend)
    async with Client(server) as client:
        await call(client, "device_connect")
        await call(client, "session_open", kind="reader")
        await call(client, "dev_sim", family="empty")
        empty = await call(client, "hf_search", family="a")
        assert empty.structured_content == {"found": False, "family": "a", "status": 1}
        applied = await call(client, "dev_sim", family="a")
        found = await call(client, "hf_search", family="a")
    assert applied.structured_content == {"sim": "a", "family": 1}
    assert found.structured_content["uid"] == "deadbeef"


@pytest.mark.anyio
async def test_dev_fault_drops_one_reply_then_recovers(tmp_path, backend):
    server = create_server(Settings(cache=tmp_path), backend)
    async with Client(server) as client:
        await call(client, "device_connect")
        await call(client, "session_open", kind="reader")
        faulted = await call(client, "dev_fault", drop=2)
        assert not faulted.is_error, text(faulted)
        dropped = await call(client, "hf_search", family="a")
        recovered = await call(client, "hf_search", family="a")
    assert dropped.is_error and "timed out" in text(dropped)
    assert recovered.structured_content["found"] is True


@pytest.mark.anyio
async def test_dev_status_and_limit_round_trip(tmp_path, backend):
    server = create_server(Settings(cache=tmp_path), backend)
    async with Client(server) as client:
        await call(client, "device_connect")
        await call(client, "session_open", kind="reader")
        await call(client, "dev_ble_limit", limit=64)
        status = await call(client, "dev_status")
        echo = await call(client, "dev_echo", payload_b64=base64.b64encode(b"ping").decode())
    assert status.structured_content["limit"] == 64
    assert status.structured_content["sim"] == 1
    assert echo.structured_content["body_b64"] == base64.b64encode(b"ping").decode()


@pytest.mark.anyio
async def test_dev_tools_need_a_dev_build(tmp_path):
    server = create_server(Settings(cache=tmp_path), FakeBackend(dev=False))
    async with Client(server) as client:
        await call(client, "device_connect")
        result = await call(client, "dev_sim", family="a")
    assert result.is_error
    assert "dev" in text(result)

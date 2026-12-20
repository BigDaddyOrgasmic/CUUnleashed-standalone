import pytest
from mcp import Client

from cu_mcp.config import Settings
from cu_mcp.server import create_server
from tests.fixtures.fake_device import FakeBackend


@pytest.mark.anyio
async def test_lists_tools(tmp_path):
    server = create_server(Settings(cache=tmp_path), FakeBackend())
    async with Client(server) as client:
        names = {tool.name for tool in (await client.list_tools()).tools}
    assert {"device_status", "slot_dump", "dev_fault", "web_open"} <= names

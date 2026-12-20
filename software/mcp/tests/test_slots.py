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


@pytest.mark.anyio
async def test_slots_decodes_types_and_nicks(tmp_path):
    server = create_server(Settings(cache=tmp_path), FakeBackend())
    async with Client(server) as client:
        result = await call(client, "slots")
    assert not result.is_error, text(result)
    slots = result.structured_content["slots"]
    assert len(slots) == 8
    assert slots[0]["hf_type"] == 0 and slots[3]["lf_type"] == 0xFFFF
    assert slots[0]["nick"]["hf"] == "" and slots[0]["nick"]["lf"] == ""


@pytest.mark.anyio
async def test_slot_restore_dumps_backs_up_and_writes(tmp_path):
    server = create_server(Settings(cache=tmp_path), FakeBackend())
    async with Client(server) as client:
        before = await call(client, "slot_dump", slot=2, sense="hf")
        assert not before.is_error, text(before)
        blob = bytes(range(256)) * 6  # 1536 bytes, over one write chunk
        result = await call(client, "slot_restore", slot=2, sense="hf", confirm=True,
                            blob_b64=base64.b64encode(blob).decode(), name="bench")
        assert not result.is_error, text(result)
        assert result.structured_content["bytes"] == len(blob)
        assert result.structured_content["backup"].endswith("-slot2-hf.bin")
        after = await call(client, "slot_dump", slot=2, sense="hf")
    assert base64.b64decode(after.structured_content["blob_b64"]) == blob
    assert list((tmp_path / "backups").glob("*-slot2-hf.bin"))


@pytest.mark.anyio
async def test_slot_clear_needs_confirm(tmp_path):
    server = create_server(Settings(cache=tmp_path), FakeBackend())
    async with Client(server) as client:
        blocked = await call(client, "slot_clear", slot=1, sense="hf")
        allowed = await call(client, "slot_clear", slot=1, sense="hf", confirm=True)
    assert blocked.is_error and "confirm=true" in text(blocked)
    assert not allowed.is_error, text(allowed)

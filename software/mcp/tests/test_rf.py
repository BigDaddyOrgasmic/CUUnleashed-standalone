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


async def reader(client):
    await call(client, "session_open", kind="reader")


@pytest.mark.anyio
async def test_tag_detect_classifies_a_uid(tmp_path, backend):
    server = create_server(Settings(cache=tmp_path), backend)
    async with Client(server) as client:
        result = await call(client, "tag_detect")
    assert not result.is_error, text(result)
    assert result.structured_content["family"] == "a"
    assert result.structured_content["uid"] == "deadbeef"
    assert result.structured_content["sak"] == 8
    assert result.structured_content["kind"] == "mifare_classic_1k"


@pytest.mark.anyio
async def test_tag_detect_reports_none_on_an_empty_field(tmp_path, backend):
    server = create_server(Settings(cache=tmp_path), backend)
    async with Client(server) as client:
        await reader(client)
        await call(client, "command", cmd=1503, body_b64="BQ==")
        result = await call(client, "tag_detect")
    assert not result.is_error, text(result)
    assert result.structured_content == {"family": "none"}


@pytest.mark.anyio
async def test_reader_mode_ends_the_session_and_verifies(tmp_path, backend):
    server = create_server(Settings(cache=tmp_path), backend)
    async with Client(server) as client:
        await reader(client)
        result = await call(client, "reader_mode", mode="emulator")
        status = await call(client, "device_status")
    assert not result.is_error, text(result)
    assert backend.mode == 0 and result.structured_content == {"mode": "emulator"}
    assert status.structured_content["session"]["lease"] == 0


@pytest.mark.anyio
async def test_searches_map_status_and_uid(tmp_path, backend):
    server = create_server(Settings(cache=tmp_path), backend)
    async with Client(server) as client:
        await reader(client)
        hf = await call(client, "hf_search", family="a")
        lf = await call(client, "lf_search", family="em410x")
        empty = await call(client, "lf_search", family="jablotron")
    assert hf.structured_content["found"] is True
    assert hf.structured_content["uid"] == "deadbeef"
    assert lf.structured_content["found"] is True and lf.structured_content["status"] == 0x40
    assert empty.structured_content["found"] is False


@pytest.mark.anyio
async def test_battery_and_settings(tmp_path, backend):
    server = create_server(Settings(cache=tmp_path), backend)
    async with Client(server) as client:
        battery = await call(client, "battery")
        changed = await call(client, "settings_set", json='{"setting": "sleep", "value": 60}')
    assert battery.structured_content == {"mv": 4516, "percent": 100}
    assert not changed.is_error, text(changed)


@pytest.mark.anyio
async def test_sniff_round_trip(tmp_path, backend):
    server = create_server(Settings(cache=tmp_path), backend)
    async with Client(server) as client:
        await reader(client)
        started = await call(client, "sniff_start", band="hf")
        batch = await call(client, "sniff_read")
        stopped = await call(client, "sniff_stop")
    assert not started.is_error, text(started)
    assert batch.structured_content["frames"] == 1
    assert stopped.structured_content == {"sniffing": None}

import time

import pytest

from cu_mcp.config import Settings
from cu_mcp.device import Device
from tests.fixtures.fake_device import FakeBackend


@pytest.fixture
def device(tmp_path):
    return Device(FakeBackend(), Settings(cache=tmp_path))


def test_info_reports_dev(device):
    info = device.info()
    assert info["version"] == "2.2"
    assert info["dev"] is True


def test_session_and_echo(device):
    assert device.open_session("reader") == 1
    status, body = device.command(1505, b"abc")
    assert (status, body) == (0, b"abc")
    device.end()
    assert device.lease == 0


def test_command_honours_sim(device):
    device.open_session("reader")
    device.command(1503, b"\x05")
    status, body = device.command(2000)
    assert status == 1 and body == b""


def test_watchdog_closes_an_idle_session():
    backend = FakeBackend()
    device = Device(backend, Settings(idle_disconnect_s=0.2))
    device.open_session("reader")
    device.start_watchdog()
    time.sleep(2)
    assert device.lease == 0 and backend.closed is True

import pytest

from cu_mcp.errors import DeviceTimeout
from cu_mcp.link import Link
from tests.fixtures.fake_port import FakePort


def echo(cmd, status, body):
    return (body, 0)


def test_request_returns_status_and_body():
    link = Link("fake", factory=lambda _port: FakePort(echo))
    link.open()
    try:
        reply = link.request(2000, b"\x01\x02")
    finally:
        link.close()
    assert reply.status == 0
    assert reply.body == b"\x01\x02"


def test_timeout_raises():
    link = Link("fake", factory=lambda _port: FakePort(lambda *_: None))
    link.open()
    try:
        with pytest.raises(DeviceTimeout):
            link.request(2000, b"", timeout=0.1)
    finally:
        link.close()


def test_unsolicited_frames_become_events():
    link = Link("fake", factory=lambda _port: FakePort(lambda *_: None))
    link.open()
    try:
        link._deliver(1091, 0x68, b"\xaa")
        events = link.events()
    finally:
        link.close()
    assert events[0].body == b"\xaa"

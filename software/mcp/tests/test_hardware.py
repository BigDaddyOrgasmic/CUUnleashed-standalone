import os

import pytest

from cu_mcp.link import Link

PORT = os.environ.get(
    "CU_MCP_PORT",
    "/dev/serial/by-id/usb-Proxgrind_ChameleonUltra:_hw_v1__fw_v514_D568AE5533CD-if02",
)

pytestmark = pytest.mark.hardware


def frame(op, correlation=1, lease=0, argument=0, body=b""):
    return bytes([1]) + correlation.to_bytes(4, "big") + bytes([op]) + \
        lease.to_bytes(4, "big") + argument.to_bytes(2, "big") + body


def test_hello_over_usb():
    link = Link(PORT).open()
    try:
        reply = link.request(1090, frame(0))
    finally:
        link.close()
    assert reply.status == 0x68
    assert reply.body[0] == 1
    assert reply.body[5] & 1  # tearoff supported

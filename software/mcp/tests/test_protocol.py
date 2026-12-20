import struct

import pytest

from cu_mcp import protocol as p


def test_frame_matches_the_reference_client(tmp_path):
    # LRC is the two's complement of the sum; reproduce the golden frame by hand.
    body = b"\x01\x02"
    head = bytes([p.SOF, 0]) + struct.pack("!HHH", 2000, 0, len(body)) + b"\x00"
    head = bytearray(head)
    head[1] = p.lrc(head[:1])
    head[8] = p.lrc(head[:8])
    golden = bytes(head) + body + bytes([p.lrc(body)])
    assert p.encode_frame(2000, body) == golden
    assert golden.hex().startswith("11ef")


def test_decoder_handles_split_and_coalesced_input():
    frame = p.encode_frame(2000, b"\xaa\xbb", 0x68)
    decoder = p.FrameDecoder()
    out = []
    for byte in frame:
        out += decoder.push(bytes([byte]))
    assert [(cmd, status, body) for cmd, status, body in out] == [(2000, 0x68, b"\xaa\xbb")]
    assert decoder.push(frame + frame)[0][0] == 2000


def test_decoder_discards_garbage_and_bad_checksums():
    decoder = p.FrameDecoder()
    assert decoder.push(b"\x00\x11\xef\x11\xef") == []
    frame = bytearray(p.encode_frame(2000))
    frame[-1] ^= 0xFF
    assert decoder.push(bytes(frame)) == []


def test_ble_envelope_round_trip():
    raw = p.encode_ble_request(7, p.OPERATION["HELLO"], 0, 0, b"")
    assert len(raw) == p.BLE_REQUEST_HEADER
    assert raw[0] == 1 and int.from_bytes(raw[1:5], "big") == 7
    status, is_json, body = p.decode_ble_reply(bytes([1, 0, 0, 0, 7, 0, 200, 0, 9]))
    assert (status, is_json, body) == (200, False, b"\x09")


def test_body_limits():
    with pytest.raises(p.ProtocolError):
        p.encode_ble_request(1, 8, 0, 0, b"x" * (p.BLE_BODY_MAX + 1))

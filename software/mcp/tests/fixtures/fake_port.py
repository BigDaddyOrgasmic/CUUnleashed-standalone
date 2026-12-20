import queue

from cu_mcp.protocol import FrameDecoder, encode_frame


class FakePort:
    """Loopback serial: bytes written are parsed and answered by a handler."""

    def __init__(self, handler):
        self.handler = handler
        self.incoming = queue.Queue()
        self.closed = False
        self.written = bytearray()
        self.decoder = FrameDecoder()

    def write(self, data):
        self.written += data
        for cmd, status, body in self.decoder.push(bytes(data)):
            reply = self.handler(cmd, status, body)
            if reply is not None:
                self.incoming.put(encode_frame(cmd, *reply))

    def read(self, _size=256):
        try:
            return self.incoming.get_nowait()
        except queue.Empty:
            return b""

    def close(self):
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

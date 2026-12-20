class CuError(Exception):
    pass


class LinkError(CuError):
    pass


class BusyError(LinkError):
    pass


class DeviceTimeout(LinkError, TimeoutError):
    pass


class DeviceStatus(CuError):
    def __init__(self, cmd: int, status: int):
        super().__init__(f"device status 0x{status:02x} for command {cmd}")
        self.cmd, self.status = cmd, status


class ApiError(CuError):
    def __init__(self, status: int, body: bytes = b""):
        super().__init__(f"web API status {status}")
        self.status, self.body = status, body

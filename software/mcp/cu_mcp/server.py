from __future__ import annotations

import logging
import sys

from mcp.server.mcpserver import MCPServer

from . import __version__
from .backend import RealBackend
from .config import Settings
from .device import Device
from .instructions import INSTRUCTIONS
from .tools import Context, register


def create_server(settings: Settings | None = None, backend=None) -> MCPServer:
    settings = (settings or Settings()).ensure()
    backend = backend or RealBackend(settings.port)
    device = Device(backend, settings)
    device.start_watchdog()
    server: MCPServer = MCPServer("cu", title="Chameleon Ultra", version=__version__,
                                  instructions=INSTRUCTIONS)
    register(server, Context(settings, device))
    server.device = device  # type: ignore[attr-defined]
    return server


def main() -> None:
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)
    create_server().run()

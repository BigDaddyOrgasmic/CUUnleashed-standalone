import pytest
from mcp.server.mcpserver.exceptions import ToolError

from cu_mcp.config import Settings
from cu_mcp.safety import guard


@pytest.mark.anyio
async def test_read_only_blocks(tmp_path):
    settings = Settings(read_only=True, cache=tmp_path)
    @guard(settings, read_only=True)
    async def act():
        return 1
    with pytest.raises(ToolError, match="Read-only"):
        await act()


@pytest.mark.anyio
async def test_destructive_needs_confirm(tmp_path):
    settings = Settings(cache=tmp_path)
    @guard(settings, destructive=True)
    async def destroy(confirm=False):
        return confirm
    with pytest.raises(ToolError, match="confirm=true"):
        await destroy()
    assert await destroy(confirm=True) is True

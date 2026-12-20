import pytest

from cu_mcp.browser import Browser, find_chrome
from cu_mcp.config import Settings

pytestmark = pytest.mark.hardware


@pytest.mark.anyio
async def test_page_evaluates_and_screenshots(tmp_path):
    settings = Settings(cache=tmp_path)
    find_chrome(settings)
    browser = Browser(settings)
    await browser.start()
    try:
        assert await browser.evaluate("1+1") == 2
        shot = await browser.screenshot(tmp_path / "shots" / "blank.png")
        assert shot.read_bytes().startswith(b"\x89PNG")
    finally:
        await browser.stop()

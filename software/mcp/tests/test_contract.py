"""Constants must match the firmware headers byte for byte."""
import re
from pathlib import Path

from cu_mcp import protocol

ROOT = Path(__file__).resolve().parents[3]


def _defines(path: Path) -> dict[str, int]:
    return {name: int(value, 0) for name, value in re.findall(r"#define (DATA_CMD_\w+)\s+\((\d+)\)", path.read_text())}


def test_data_commands():
    values = _defines(ROOT / "firmware/application/src/data_cmd.h")
    assert protocol.WEB_API == values["DATA_CMD_WEB_API"]
    assert protocol.WEB_EVENT == values["DATA_CMD_WEB_EVENT"]
    for name, number in protocol.DEV.items():
        assert number == values[f"DATA_CMD_DEV_{name}"]


def test_ble_operations():
    text = (ROOT / "firmware/application/src/net/ble_api.h").read_text()
    operations = {name: int(value) for name, value in re.findall(r"(BLE_API_[A-Z0-9_]+)\s*=\s*(\d+)", text)}
    assert operations
    for name, number in operations.items():
        assert protocol.OPERATION[name.removeprefix("BLE_API_")] == number

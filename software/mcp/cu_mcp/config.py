from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CACHE = ROOT / ".cache/mcp"


def _flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Settings:
    port: str = field(default_factory=lambda: os.environ.get("CU_MCP_PORT", "auto"))
    read_only: bool = field(default_factory=lambda: _flag("CU_MCP_READ_ONLY"))
    idle_disconnect_s: float = field(
        default_factory=lambda: float(os.environ.get("CU_MCP_IDLE_DISCONNECT_S", "60"))
    )
    cache: Path = CACHE
    site: Path = CACHE.parent / "web/assets/site"
    chrome: str = field(default_factory=lambda: os.environ.get("CU_MCP_CHROME", ""))
    cli: Path = field(default_factory=lambda: Path(
        os.environ.get("CU_MCP_CLI", str(ROOT / "software/target/release/chameleon"))))

    def ensure(self) -> Settings:
        for path in (self.cache / "shots", self.cache / "backups"):
            path.mkdir(parents=True, exist_ok=True)
        return self

"""All runtime configuration in one place. Everything has a safe offline default."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]


@dataclass
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(os.environ.get("CONCORD_DATA", "var")))
    approvers: frozenset = field(
        default_factory=lambda: frozenset(
            x.strip() for x in os.environ.get("APPROVERS", "demo-reviewer").split(",") if x.strip()
        )
    )
    approval_ttl_s: float = float(os.environ.get("APPROVAL_TTL_S", 7 * 86400))
    sandbox_backend: str = os.environ.get("SANDBOX_BACKEND", "local")  # local | docker
    index_dir: Path = field(
        default_factory=lambda: Path(os.environ.get("INDEX_DIR", str(SRC / "data" / "index")))
    )
    finding_risk: str = os.environ.get("FINDING_RISK", "high")  # risk tier of filing a finding
    rate_per_minute: int = int(os.environ.get("RATE_LIMIT_PER_MIN", 60))

    def __post_init__(self):
        self.data_dir = Path(self.data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)

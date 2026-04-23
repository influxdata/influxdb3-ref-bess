"""Simulator runtime configuration loaded from environment."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path


def _read_token() -> str:
    """Prefer INFLUX_TOKEN env var; fall back to the JSON token file created
    by `influxdb3 create token --output-file`."""
    if tok := os.environ.get("INFLUX_TOKEN"):
        return tok
    path = os.environ.get("INFLUX_TOKEN_FILE")
    if not path:
        raise RuntimeError("set INFLUX_TOKEN or INFLUX_TOKEN_FILE")
    data = json.loads(Path(path).read_text())
    return data["token"]


@dataclass
class Config:
    influx_url: str
    influx_token: str
    influx_db: str
    rate_pps: int          # aggregate points per second
    n_packs: int
    seed: int | None
    duration_s: int | None  # None = run forever

    @classmethod
    def from_env(cls) -> "Config":
        return cls(
            influx_url=os.environ.get("INFLUX_URL", "http://influxdb3:8181"),
            influx_token=_read_token(),
            influx_db=os.environ.get("INFLUX_DB", "bess"),
            rate_pps=int(os.environ.get("SIM_RATE", "50")),
            n_packs=int(os.environ.get("SIM_CARDINALITY", "4")),
            seed=int(os.environ["SIM_SEED"]) if os.environ.get("SIM_SEED") else None,
            duration_s=int(os.environ["SIM_DURATION"]) if os.environ.get("SIM_DURATION") else None,
        )

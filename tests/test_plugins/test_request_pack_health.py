from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


def _load_plugin():
    path = Path(__file__).resolve().parents[2] / "plugins" / "request_pack_health.py"
    spec = importlib.util.spec_from_file_location("request_pack_health", path)
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    sys.modules["request_pack_health"] = mod
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


class FakeInflux:
    def __init__(self, results_by_prefix: dict[str, list[dict]]) -> None:
        self._by_prefix = results_by_prefix
        self.queries: list[str] = []

    def query(self, sql: str):
        self.queries.append(sql)
        for prefix, rows in self._by_prefix.items():
            if prefix in sql:
                return rows
        return []

    def info(self, _msg: str):
        pass


def test_returns_400_if_missing_pack_id():
    mod = _load_plugin()
    fake = FakeInflux({})
    resp = mod.process_request(fake, {}, {}, b"", args=None)
    assert resp["status"] == 400
    assert "pack_id" in resp["body"]["error"]


def test_returns_200_with_latest_readings_and_alert():
    mod = _load_plugin()
    fake = FakeInflux(
        {
            "FROM pack_readings": [
                {"time": 1700000000, "current_a": -5.0, "soc": 0.63, "soh": 0.97},
            ],
            "FROM alerts": [
                {
                    "time": 1700000001,
                    "reason": "thermal_runaway",
                    "severity": "critical",
                    "source": "wal_thermal_runaway",
                    "value": 80.0,
                },
            ],
        }
    )
    resp = mod.process_request(fake, {"pack_id": "pack-0"}, {}, b"", args=None)
    assert resp["status"] == 200
    body = resp["body"]
    assert body["pack_id"] == "pack-0"
    assert body["latest"]["soc"] == 0.63
    assert body["latest"]["soh"] == 0.97
    assert body["latest_alert"]["reason"] == "thermal_runaway"


def test_returns_200_with_null_alert_if_none():
    mod = _load_plugin()
    fake = FakeInflux(
        {
            "FROM pack_readings": [{"time": 1, "current_a": 0.0, "soc": 0.5, "soh": 1.0}],
            "FROM alerts": [],
        }
    )
    resp = mod.process_request(fake, {"pack_id": "pack-9"}, {}, b"", args=None)
    assert resp["status"] == 200
    assert resp["body"]["latest_alert"] is None

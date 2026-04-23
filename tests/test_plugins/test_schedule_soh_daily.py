from __future__ import annotations

import importlib.util
import sys
from datetime import UTC, datetime
from pathlib import Path


def _load_plugin():
    path = Path(__file__).resolve().parents[2] / "plugins" / "schedule_soh_daily.py"
    spec = importlib.util.spec_from_file_location("schedule_soh_daily", path)
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    sys.modules["schedule_soh_daily"] = mod
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


class FakeLineBuilder:
    def __init__(self, m: str) -> None:
        self.m = m
        self.tags: dict[str, str] = {}
        self.fields: dict[str, object] = {}

    def tag(self, k: str, v: str):
        self.tags[k] = v
        return self

    def float64_field(self, k: str, v: float):
        self.fields[k] = v
        return self

    def int64_field(self, k: str, v: int):
        self.fields[k] = v
        return self


class FakeInflux:
    def __init__(self, query_result: list[dict]) -> None:
        self._q = query_result
        self.writes: list[FakeLineBuilder] = []
        self.queries: list[str] = []

    def query(self, sql: str):
        self.queries.append(sql)
        return self._q

    def write(self, lb):
        self.writes.append(lb)

    def info(self, _msg: str):
        pass


def test_writes_one_rollup_row_per_pack(monkeypatch):
    mod = _load_plugin()
    monkeypatch.setattr(mod, "LineBuilder", FakeLineBuilder, raising=False)
    fake = FakeInflux(
        query_result=[
            {
                "pack_id": "pack-0",
                "min_voltage": 3.1,
                "max_temperature_c": 42.0,
                "avg_current_a": 5.0,
                "last_soc": 0.65,
                "last_soh": 0.98,
                "sample_count": 1234,
            },
            {
                "pack_id": "pack-1",
                "min_voltage": 3.3,
                "max_temperature_c": 38.0,
                "avg_current_a": -2.0,
                "last_soc": 0.71,
                "last_soh": 0.97,
                "sample_count": 1000,
            },
        ]
    )
    mod.process_scheduled_call(fake, call_time=datetime(2026, 4, 23, 0, 5, tzinfo=UTC))
    assert len(fake.writes) == 2
    assert fake.writes[0].m == "pack_rollup_1h"
    assert fake.writes[0].tags["pack_id"] == "pack-0"
    assert fake.writes[0].fields["min_voltage"] == 3.1
    assert fake.writes[0].fields["max_temperature_c"] == 42.0
    assert fake.writes[0].fields["avg_current_a"] == 5.0
    assert fake.writes[0].fields["last_soc"] == 0.65
    assert fake.writes[0].fields["last_soh"] == 0.98
    assert fake.writes[0].fields["sample_count"] == 1234


def test_no_writes_when_no_rows(monkeypatch):
    mod = _load_plugin()
    monkeypatch.setattr(mod, "LineBuilder", FakeLineBuilder, raising=False)
    fake = FakeInflux(query_result=[])
    mod.process_scheduled_call(fake, call_time=datetime.now(tz=UTC))
    assert fake.writes == []

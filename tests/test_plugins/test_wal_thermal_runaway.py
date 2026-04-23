"""Unit-test the WAL thermal-runaway plugin with a recording fake.

The real Processing Engine API gives plugins an `influxdb3_local` object and a
`table_batches` iterable of {"table_name": str, "rows": list[dict]}. We simulate
both here.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


def _load_plugin():
    """Load plugins/wal_thermal_runaway.py as a module."""
    plugin_path = Path(__file__).resolve().parents[2] / "plugins" / "wal_thermal_runaway.py"
    spec = importlib.util.spec_from_file_location("wal_thermal_runaway", plugin_path)
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    sys.modules["wal_thermal_runaway"] = mod
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


class FakeLineBuilder:
    def __init__(self, measurement: str) -> None:
        self.measurement = measurement
        self.tags: dict[str, str] = {}
        self.fields: dict[str, object] = {}

    def tag(self, k: str, v: str) -> FakeLineBuilder:
        self.tags[k] = v
        return self

    def string_field(self, k: str, v: str) -> FakeLineBuilder:
        self.fields[k] = v
        return self

    def float64_field(self, k: str, v: float) -> FakeLineBuilder:
        self.fields[k] = v
        return self


class RecordingInflux:
    def __init__(self) -> None:
        self.writes: list[FakeLineBuilder] = []
        self.logs: list[tuple[str, str]] = []

    def write(self, line: FakeLineBuilder) -> None:
        self.writes.append(line)

    def info(self, msg: str) -> None:
        self.logs.append(("info", msg))

    def warn(self, msg: str) -> None:
        self.logs.append(("warn", msg))


def _batch(table: str, rows: list[dict]) -> dict:
    return {"table_name": table, "rows": rows}


def test_no_alert_below_threshold(monkeypatch):
    mod = _load_plugin()
    monkeypatch.setattr(mod, "LineBuilder", FakeLineBuilder, raising=False)
    fake = RecordingInflux()
    mod.process_writes(
        fake,
        [
            _batch(
                "cell_readings",
                [
                    {
                        "site": "S1",
                        "pack_id": "pack-0",
                        "module_id": "mod-0",
                        "cell_id": "cell-1",
                        "voltage": 3.8,
                        "temperature_c": 30.0,
                        "time": 1,
                    }
                ],
            )
        ],
        args={"threshold": "70"},
    )
    assert fake.writes == []


def test_alert_on_high_temperature(monkeypatch):
    mod = _load_plugin()
    monkeypatch.setattr(mod, "LineBuilder", FakeLineBuilder, raising=False)
    fake = RecordingInflux()
    mod.process_writes(
        fake,
        [
            _batch(
                "cell_readings",
                [
                    {
                        "site": "S1",
                        "pack_id": "pack-0",
                        "module_id": "mod-3",
                        "cell_id": "cell-5",
                        "voltage": 3.8,
                        "temperature_c": 80.0,
                        "time": 1,
                    }
                ],
            )
        ],
        args={"threshold": "70"},
    )
    assert len(fake.writes) == 1
    w = fake.writes[0]
    assert w.measurement == "alerts"
    assert w.tags["source"] == "wal_thermal_runaway"
    assert w.tags["severity"] == "critical"
    assert w.tags["pack_id"] == "pack-0"
    assert w.fields["reason"] == "thermal_runaway"
    assert w.fields["value"] == 80.0


def test_uses_default_threshold_if_missing(monkeypatch):
    mod = _load_plugin()
    monkeypatch.setattr(mod, "LineBuilder", FakeLineBuilder, raising=False)
    fake = RecordingInflux()
    # Default threshold is 70.
    mod.process_writes(
        fake,
        [
            _batch(
                "cell_readings",
                [
                    {
                        "site": "S1",
                        "pack_id": "pack-0",
                        "module_id": "mod-3",
                        "cell_id": "cell-5",
                        "voltage": 3.8,
                        "temperature_c": 75.0,
                        "time": 1,
                    }
                ],
            )
        ],
        args=None,
    )
    assert len(fake.writes) == 1


def test_ignores_other_tables(monkeypatch):
    mod = _load_plugin()
    monkeypatch.setattr(mod, "LineBuilder", FakeLineBuilder, raising=False)
    fake = RecordingInflux()
    mod.process_writes(
        fake,
        [
            _batch(
                "pack_readings",
                [
                    {
                        "site": "S1",
                        "pack_id": "pack-0",
                        "current_a": 1.0,
                        "soc": 0.5,
                        "soh": 0.95,
                        "time": 1,
                    }
                ],
            )
        ],
        args={"threshold": "70"},
    )
    assert fake.writes == []

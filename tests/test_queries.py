"""Unit-test the UI query layer with a recording fake client."""

from __future__ import annotations

from ui.queries import (
    Queries,
    validate_pack_id,
)


class FakeClient:
    def __init__(self, rows_by_substring: dict[str, list[dict]]) -> None:
        self._rows = rows_by_substring
        self.calls: list[str] = []

    def query(self, sql: str, database: str) -> list[dict]:
        self.calls.append(sql)
        for sub, rows in self._rows.items():
            if sub in sql:
                return rows
        return []


def test_validate_pack_id_accepts_safe_ids():
    assert validate_pack_id("pack-0") == "pack-0"
    assert validate_pack_id("pack-99") == "pack-99"


def test_validate_pack_id_rejects_injection():
    import pytest

    for bad in ["' OR 1=1 --", "pack-0; DROP", "pack 0", ""]:
        with pytest.raises(ValueError):
            validate_pack_id(bad)


def test_kpi_summary_shape():
    fake = FakeClient(
        {
            "FROM pack_readings": [{"avg_soc": 0.72, "avg_soh": 0.96, "pack_count": 4}],
            "FROM inverter_readings": [{"total_power_kw": 120.4}],
            "FROM alerts": [{"alert_count_1h": 3}],
        }
    )
    q = Queries(fake, database="bess")
    out = q.kpi_summary()
    assert out["avg_soc"] == 0.72
    assert out["avg_soh"] == 0.96
    assert out["total_power_kw"] == 120.4
    assert out["pack_count"] == 4
    assert out["alerts_1h"] == 3


def test_cell_voltage_series_sql_uses_pack_id():
    fake = FakeClient({"FROM cell_readings": [{"t": 1, "min_v": 3.1}, {"t": 2, "min_v": 3.2}]})
    q = Queries(fake, database="bess")
    rows = q.pack_min_cell_voltage("pack-0", window="5m")
    assert rows == [{"t": 1, "min_v": 3.1}, {"t": 2, "min_v": 3.2}]
    assert "pack_id = 'pack-0'" in fake.calls[0]


def test_cell_voltage_series_rejects_bad_pack_id():
    import pytest

    fake = FakeClient({})
    q = Queries(fake, database="bess")
    with pytest.raises(ValueError):
        q.pack_min_cell_voltage("pack-0; DROP", window="5m")


def test_recent_alerts_returns_rows():
    fake = FakeClient(
        {
            "FROM alerts": [
                {
                    "time": 1,
                    "reason": "thermal_runaway",
                    "severity": "critical",
                    "pack_id": "pack-0",
                    "value": 80.0,
                },
            ]
        }
    )
    q = Queries(fake, database="bess")
    rows = q.recent_alerts(limit=10)
    assert len(rows) == 1
    assert rows[0]["reason"] == "thermal_runaway"


def test_cell_heatmap_latest_uses_last_cache():
    """Heatmap MUST query the LVC, not scan cell_readings — orders of
    magnitude cheaper at high cardinality."""
    fake = FakeClient(
        {
            "last_cache('cell_readings'": [
                {
                    "pack_id": "pack-0",
                    "module_id": "mod-0",
                    "cell_id": "cell-0",
                    "voltage": 3.8,
                    "temperature_c": 27.1,
                }
            ]
        }
    )
    q = Queries(fake, database="bess")
    rows = q.cell_heatmap_latest()
    assert rows[0]["voltage"] == 3.8
    assert "last_cache('cell_readings', 'cell_last')" in fake.calls[0]

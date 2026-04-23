"""Scenario integration test: cell_drift leaves a low-voltage signature.

The current WAL plugin only checks temperature; cell_drift intentionally
does NOT trigger an alert (future exercise per ARCHITECTURE.md §10). This
test verifies the scenario's writes land at the expected target cell and
drive the minimum voltage below nominal.
"""

from __future__ import annotations

import pytest

from simulator.scenarios import cell_drift
from simulator.writer import InfluxDB3Writer
from tests.conftest import query_sql


@pytest.mark.scenario
def test_cell_drift_drops_target_voltage(running_stack, monkeypatch):
    url, token, db = running_stack

    # Speed up: ~3s of drift to clear nominal instead of 30s.
    monkeypatch.setattr(cell_drift, "DROP_V_PER_S", 0.2)

    writer = InfluxDB3Writer(url=url, token=token, database=db)
    try:
        cell_drift.run(writer=writer)
    finally:
        writer.close()

    rows = query_sql(
        url, token, db,
        "SELECT MIN(voltage) AS v FROM cell_readings "
        "WHERE cell_id = 'cell-8' AND pack_id = 'pack-1' "
        "AND time >= NOW() - INTERVAL '2 minutes'",
    )
    assert rows and rows[0]["v"] is not None
    assert rows[0]["v"] <= 3.2, (
        f"expected drift to drop voltage below 3.2V, saw MIN={rows[0]['v']}"
    )

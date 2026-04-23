"""Scenario integration test: thermal_runaway scenario triggers the WAL plugin.

Runs the `thermal_runaway` scenario (shortened for test speed) against the
already-running compose stack and asserts that the WAL plugin wrote at
least one new alert row with `reason='thermal_runaway'`.
"""

from __future__ import annotations

import time

import pytest

from simulator.scenarios import thermal_runaway
from simulator.writer import InfluxDB3Writer
from tests.conftest import count_rows


@pytest.mark.scenario
def test_thermal_runaway_produces_alert(running_stack, monkeypatch):
    url, token, db = running_stack

    # Baseline alert count.
    before = count_rows(url, token, db, "FROM alerts WHERE reason = 'thermal_runaway'")

    # Shorten the hold phase so the test runs in ~30s instead of ~90s.
    monkeypatch.setattr(thermal_runaway, "HOLD_DURATION_S", 5)

    writer = InfluxDB3Writer(url=url, token=token, database=db)
    try:
        thermal_runaway.run(writer=writer)
    finally:
        writer.close()

    # The WAL plugin fires on every write batch; alerts should land within
    # a few seconds. Poll up to 30s to absorb batching/processing latency.
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        after = count_rows(url, token, db,
                           "FROM alerts WHERE reason = 'thermal_runaway'")
        if after > before:
            return
        time.sleep(1)
    pytest.fail(f"no new thermal_runaway alert within 30s (before={before}, after={after})")

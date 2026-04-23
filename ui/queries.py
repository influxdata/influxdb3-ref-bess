"""Named SQL queries for the BESS UI.

All SQL lives here. Each function has a docstring with:
  (a) what it returns,
  (b) which UI route uses it,
  (c) why this query is the right one for this vertical.

This file is the primary teaching artifact for how to model BESS data in
InfluxDB 3 — read this file to see what the domain cares about.
"""

from __future__ import annotations

import re
from typing import Any, Protocol

_SAFE_PACK_ID = re.compile(r"^pack-\d{1,4}$")


def validate_pack_id(pack_id: str) -> str:
    """Raise ValueError if `pack_id` is not a safe identifier."""
    if not isinstance(pack_id, str) or not _SAFE_PACK_ID.match(pack_id):
        raise ValueError(f"unsafe pack_id: {pack_id!r}")
    return pack_id


class _ClientLike(Protocol):
    def query(self, sql: str, database: str) -> list[dict[str, Any]]: ...


class Queries:
    """All UI queries. Pass in any object with `.query(sql, database)`."""

    def __init__(self, client: _ClientLike, database: str) -> None:
        self._client = client
        self._db = database

    # ------------------------------------------------------------------ KPIs

    def kpi_summary(self) -> dict[str, Any]:
        """Top KPI row: avg_soc, avg_soh, total_power_kw, pack_count, alerts_1h.

        Used by: /partials/kpi_row.
        Why: one-shot health snapshot suitable for a 2-second poll.
        """
        pack_rows = self._client.query(
            "SELECT AVG(soc) AS avg_soc, AVG(soh) AS avg_soh, "
            "COUNT(DISTINCT pack_id) AS pack_count "
            "FROM pack_readings WHERE time >= NOW() - INTERVAL '5 minutes'",
            database=self._db,
        )
        inverter_rows = self._client.query(
            "SELECT SUM(power_kw) AS total_power_kw "
            "FROM inverter_readings WHERE time >= NOW() - INTERVAL '1 minute'",
            database=self._db,
        )
        alert_rows = self._client.query(
            "SELECT COUNT(*) AS alert_count_1h FROM alerts WHERE time >= NOW() - INTERVAL '1 hour'",
            database=self._db,
        )
        p = pack_rows[0] if pack_rows else {"avg_soc": None, "avg_soh": None, "pack_count": 0}
        inv = inverter_rows[0] if inverter_rows else {"total_power_kw": None}
        a = alert_rows[0] if alert_rows else {"alert_count_1h": 0}
        return {**p, **inv, "alerts_1h": a["alert_count_1h"]}

    # ------------------------------------------------------------- Time series

    def pack_min_cell_voltage(self, pack_id: str, window: str = "5m") -> list[dict[str, Any]]:
        """Min cell voltage per minute for one pack, over the window.

        Used by: /partials/chart/pack_voltage.
        Why: catches cells drifting low before BMS trips — the key BESS signal.
        """
        pid = validate_pack_id(pack_id)
        win = _validate_window(window)
        sql = (
            "SELECT date_bin(INTERVAL '1 minute', time) AS t, MIN(voltage) AS min_v "
            f"FROM cell_readings WHERE pack_id = '{pid}' "
            f"AND time >= NOW() - INTERVAL '{win}' GROUP BY 1 ORDER BY 1"
        )
        return self._client.query(sql, database=self._db)

    def pack_max_cell_temperature(self, pack_id: str, window: str = "5m") -> list[dict[str, Any]]:
        """Max cell temperature per minute per pack, over the window.

        Used by: /partials/chart/pack_temperature.
        Why: thermal excursions precede runaway; the max cell is the worst.
        """
        pid = validate_pack_id(pack_id)
        win = _validate_window(window)
        sql = (
            "SELECT date_bin(INTERVAL '1 minute', time) AS t, MAX(temperature_c) AS max_t "
            f"FROM cell_readings WHERE pack_id = '{pid}' "
            f"AND time >= NOW() - INTERVAL '{win}' GROUP BY 1 ORDER BY 1"
        )
        return self._client.query(sql, database=self._db)

    def inverter_power(self, window: str = "30m") -> list[dict[str, Any]]:
        """Inverter power trace (kW) over the window.

        Used by: /partials/chart/inverter.
        Why: reveals diurnal charging/discharging cycle at a glance.
        """
        win = _validate_window(window)
        sql = (
            "SELECT date_bin(INTERVAL '30 seconds', time) AS t, AVG(power_kw) AS p "
            f"FROM inverter_readings WHERE time >= NOW() - INTERVAL '{win}' "
            "GROUP BY 1 ORDER BY 1"
        )
        return self._client.query(sql, database=self._db)

    # ------------------------------------------------------------------ Heatmap

    def cell_heatmap_latest(self) -> list[dict[str, Any]]:
        """Latest voltage and temperature per cell across all packs.

        Used by: /partials/heatmap.
        Why: instant visual spot-check for any hot/low cell — the "at a glance"
        view every BESS operator wants. Backed by the Last Value Cache
        (`cell_last`) for sub-ms response regardless of historical table size.
        Returns exactly one row per (site, pack_id, module_id, cell_id) tuple
        — 768 cells at default scale.

        Note on syntax: `last_cache(<table>, <cache_name>)` is a table-valued
        function. Arguments MUST be single-quoted strings. `cache_name` is
        omittable if the table has only one LVC.
        """
        sql = (
            "SELECT pack_id, module_id, cell_id, voltage, temperature_c "
            "FROM last_cache('cell_readings', 'cell_last') "
            "ORDER BY pack_id, module_id, cell_id"
        )
        return self._client.query(sql, database=self._db)

    # ------------------------------------------------------------------ Alerts

    def recent_alerts(self, limit: int = 20) -> list[dict[str, Any]]:
        """Most recent alerts written by Processing Engine plugins.

        Used by: /partials/alerts.
        Why: show the audit log of anomalies caught by WAL triggers.
        """
        assert 1 <= limit <= 1000
        sql = (
            "SELECT time, reason, severity, pack_id, value "
            f"FROM alerts ORDER BY time DESC LIMIT {int(limit)}"
        )
        return self._client.query(sql, database=self._db)


_SAFE_WINDOW = re.compile(r"^\d{1,3}[smhd]$")


def _validate_window(window: str) -> str:
    if not isinstance(window, str) or not _SAFE_WINDOW.match(window):
        raise ValueError(f"unsafe window: {window!r}")
    unit = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days"}[window[-1]]
    return f"{int(window[:-1])} {unit}"

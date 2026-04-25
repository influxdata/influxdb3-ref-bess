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
import threading
import time
from concurrent.futures import ThreadPoolExecutor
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
    """All UI queries. Pass in any object with `.query(sql, database)`.

    Multi-query methods (kpi_summary, kpi_sparklines, site_state, …) fan out
    their work across a thread pool so the route's wall-clock latency is the
    SLOWEST round-trip, not the sum. Per-route query counts are tracked in a
    thread-local that the route reads via `queries_executed()` for display.
    """

    def __init__(self, client: _ClientLike, database: str, max_workers: int = 12) -> None:
        self._client = client
        self._db = database
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="ui-query")
        self._tl = threading.local()

    # ── per-request query tracking ───────────────────────────────────────
    # The route thread starts a request via begin(), then dispatches multi-
    # query work into the pool's worker threads. Each worker times its own
    # call and appends (name, elapsed_ms) to a request-scoped shared list
    # under a lock. After futures.result() returns, the route reads the
    # list back and surfaces per-query timings to the template.

    def begin(self) -> None:
        """Reset per-request timing tracking. Call at route entry."""
        self._tl.timings = []
        self._tl.lock = threading.Lock()

    def queries_executed(self) -> int:
        return len(getattr(self._tl, "timings", []))

    def query_timings(self) -> list[tuple[str, float]]:
        """Per-query (name, elapsed_ms) tuples for the current request."""
        return list(getattr(self._tl, "timings", []))

    def _timings_handle(self) -> tuple[list, threading.Lock] | None:
        """Capture the route thread's timings list+lock so workers can append."""
        timings = getattr(self._tl, "timings", None)
        lock = getattr(self._tl, "lock", None)
        if timings is None or lock is None:
            return None
        return timings, lock

    # ── parallel query helper ────────────────────────────────────────────
    def _query_parallel(self, sqls: dict[str, str]) -> dict[str, list[dict[str, Any]]]:
        """Fan out a dict of named SQLs across the pool; return {name: rows}.

        Each worker times its call and appends (name, elapsed_ms) to the
        request's shared timings list. Per-query exceptions (e.g. a 4xx
        from a missing table on first boot before the simulator/plugins
        have written) are CAUGHT and logged — the failing query yields
        an empty list, every other query in the batch still gets through.
        """
        import logging

        handle = self._timings_handle()
        log = logging.getLogger("ui.queries")

        def _run(name: str, sql: str) -> list[dict[str, Any]]:
            t0 = time.perf_counter()
            try:
                return self._client.query(sql, self._db)
            except Exception as e:  # noqa: BLE001
                log.warning("query %r failed: %s", name, e)
                return []
            finally:
                if handle is not None:
                    timings_list, lock = handle
                    with lock:
                        timings_list.append((name, (time.perf_counter() - t0) * 1000.0))

        futures = {name: self._pool.submit(_run, name, sql) for name, sql in sqls.items()}
        return {name: fut.result() for name, fut in futures.items()}

    def _query_one(self, name_or_sql: str, sql: str | None = None) -> list[dict[str, Any]]:
        """Single-query helper. Records (name, elapsed_ms) for the request.

        Two call shapes:
            self._query_one("SELECT …")               # name = "query"
            self._query_one("alerts", "SELECT …")     # name = "alerts"
        """
        import logging

        log = logging.getLogger("ui.queries")
        if sql is None:
            sql, name = name_or_sql, "query"
        else:
            name = name_or_sql
        handle = self._timings_handle()
        t0 = time.perf_counter()
        try:
            return self._client.query(sql, self._db)
        except Exception as e:  # noqa: BLE001
            log.warning("query %r failed: %s", name, e)
            return []
        finally:
            if handle is not None:
                timings_list, lock = handle
                with lock:
                    timings_list.append((name, (time.perf_counter() - t0) * 1000.0))

    # ------------------------------------------------------------------ KPIs

    def writes_per_second(self, window_s: int = 10) -> float:
        """Live ingest rate — total points/sec across all simulator tables.

        Used by: /partials/kpi_row (INGEST tile, called inside kpi_summary).
        Why: shows the live write pressure on the database. Key proof point
        of the demo — 'this dashboard you're looking at is fed by ~N
        thousand points per second flowing in right now'.

        Only counts `cell_readings` (the dominant table — ~99.4% of total
        throughput: 768 cells vs 4 packs + 1 inverter per tick). Scales up
        by ~1.006 to stay truthful without an extra round-trip.
        """
        rows = self._query_one(
            "writes_10s",
            f"SELECT COUNT(*) AS n FROM cell_readings "
            f"WHERE time >= NOW() - INTERVAL '{int(window_s)} seconds'",
        )
        if not rows or rows[0].get("n") is None:
            return 0.0
        cells_per_s = int(rows[0]["n"]) / max(window_s, 1)
        return cells_per_s * 1.006

    def kpi_summary(self) -> dict[str, Any]:
        """Top KPI row: SoC, SoH, inverter kW, hottest cell, lowest cell V,
        alerts/h, writes/sec.

        Used by: /partials/kpi_row.
        Why: one-shot health snapshot suitable for a 2-second poll. The five
        SQL queries below run **in parallel** via the thread pool, so the
        route latency is the slowest single query, not their sum.
        """
        sqls = {
            "pack": (
                "SELECT AVG(soc) AS avg_soc, AVG(soh) AS avg_soh, "
                "COUNT(DISTINCT pack_id) AS pack_count "
                "FROM pack_readings WHERE time >= NOW() - INTERVAL '5 minutes'"
            ),
            "inverter": (
                "SELECT AVG(power_kw) AS total_power_kw "
                "FROM inverter_readings WHERE time >= NOW() - INTERVAL '30 seconds'"
            ),
            "alerts": (
                "SELECT COUNT(*) AS alert_count_1h FROM alerts "
                "WHERE time >= NOW() - INTERVAL '1 hour'"
            ),
            "cell_temp": (
                "SELECT MAX(temperature_c) AS hottest, MIN(voltage) AS lowest_v "
                "FROM last_cache('cell_readings', 'cell_last')"
            ),
            "writes": (
                "SELECT COUNT(*) AS n FROM cell_readings "
                "WHERE time >= NOW() - INTERVAL '10 seconds'"
            ),
        }
        r = self._query_parallel(sqls)
        p = r["pack"][0] if r["pack"] else {"avg_soc": None, "avg_soh": None, "pack_count": 0}
        inv = r["inverter"][0] if r["inverter"] else {"total_power_kw": None}
        a = r["alerts"][0] if r["alerts"] else {"alert_count_1h": 0}
        c = r["cell_temp"][0] if r["cell_temp"] else {"hottest": None, "lowest_v": None}
        n_writes = (
            int(r["writes"][0]["n"]) if r["writes"] and r["writes"][0].get("n") is not None else 0
        )
        wps = (n_writes / 10.0) * 1.006
        return {**p, **inv, **c, "alerts_1h": a["alert_count_1h"], "writes_per_sec": wps}

    def kpi_sparklines(self) -> dict[str, list[float]]:
        """15-minute trend series for KPI tiles, binned by minute.

        Returns {soc: [...], power: [...], hottest: [...], alerts: [...]}.
        Used by: /partials/kpi_row (inline SVG sparklines).
        Why: context beats a single number — even a 10-point sparkline tells
        the operator "trending up / down / flat" at a glance.

        Four SQL queries run **in parallel** via the thread pool.
        """
        sqls = {
            "spark_soc": (
                "SELECT date_bin(INTERVAL '1 minute', time) AS t, AVG(soc) AS v "
                "FROM pack_readings WHERE time >= NOW() - INTERVAL '15 minutes' "
                "GROUP BY 1 ORDER BY 1"
            ),
            "spark_power": (
                "SELECT date_bin(INTERVAL '1 minute', time) AS t, AVG(power_kw) AS v "
                "FROM inverter_readings WHERE time >= NOW() - INTERVAL '15 minutes' "
                "GROUP BY 1 ORDER BY 1"
            ),
            # Tighter window + coarser bins keep the row count modest. At
            # default scale `cell_readings` 15-min sparkline = ~345k rows
            # scanned (~700 ms alone) — single-handedly defeats parallelism.
            # 5 min × 30 s bins = ~115k rows (~200 ms).
            "spark_hottest": (
                "SELECT date_bin(INTERVAL '30 seconds', time) AS t, MAX(temperature_c) AS v "
                "FROM cell_readings WHERE time >= NOW() - INTERVAL '5 minutes' "
                "GROUP BY 1 ORDER BY 1"
            ),
            "spark_alerts": (
                "SELECT date_bin(INTERVAL '1 minute', time) AS t, COUNT(*) AS v "
                "FROM alerts WHERE time >= NOW() - INTERVAL '15 minutes' "
                "GROUP BY 1 ORDER BY 1"
            ),
        }
        r = self._query_parallel(sqls)

        def _series(rows: list[dict[str, Any]]) -> list[float]:
            return [float(x["v"]) if x.get("v") is not None else 0.0 for x in rows]

        return {
            "soc": _series(r["spark_soc"]),
            "power": _series(r["spark_power"]),
            "hottest": _series(r["spark_hottest"]),
            "alerts": _series(r["spark_alerts"]),
        }

    # ------------------------------------------------------------- Site state

    def site_state(self) -> dict[str, Any]:
        """Current site mode (CHARGING / DISCHARGING / IDLE / ALARM).

        Used by: /partials/site_state + /partials/energy_flow.
        Why: the operator's most important at-a-glance question — "what is
        the site doing right now, and is it OK?"

        Mode logic:
          - avg(pack_readings.current_a) over 30s determines direction
            (+ = charging cells, - = discharging)
          - critical alerts in the last 5 minutes override mode to ALARM
          - |current| below a dead-band is IDLE
        """
        sqls = {
            "cur": (
                "SELECT AVG(current_a) AS avg_cur, SUM(current_a) AS sum_cur, "
                "COUNT(DISTINCT pack_id) AS n_packs "
                "FROM pack_readings WHERE time >= NOW() - INTERVAL '30 seconds'"
            ),
            "inv": (
                "SELECT AVG(power_kw) AS power_kw "
                "FROM inverter_readings WHERE time >= NOW() - INTERVAL '30 seconds'"
            ),
            "alerts": (
                "SELECT severity, COUNT(*) AS n FROM alerts "
                "WHERE time >= NOW() - INTERVAL '5 minutes' GROUP BY severity"
            ),
        }
        r = self._query_parallel(sqls)
        cur = r["cur"][0] if r["cur"] else {"avg_cur": 0.0, "sum_cur": 0.0, "n_packs": 0}
        inv = r["inv"][0] if r["inv"] else {"power_kw": 0.0}
        alert_rows = r["alerts"]
        avg_cur = float(cur.get("avg_cur") or 0.0)
        sum_cur = float(cur.get("sum_cur") or 0.0)
        n_packs = int(cur.get("n_packs") or 0)
        power_kw = float(inv.get("power_kw") or 0.0)
        sev_counts = {r["severity"]: int(r["n"]) for r in alert_rows}
        crit_count = sev_counts.get("critical", 0)
        warn_count = sev_counts.get("warn", 0)

        dead_band = 5.0  # amps
        if crit_count > 0:
            mode = "alarm"
        elif abs(avg_cur) < dead_band:
            mode = "idle"
        elif avg_cur > 0:
            mode = "charging"
        else:
            mode = "discharging"

        return {
            "mode": mode,
            "avg_current_a": avg_cur,
            "sum_current_a": sum_cur,
            "power_kw": power_kw,
            "n_packs": n_packs,
            "critical_count": crit_count,
            "warn_count": warn_count,
        }

    # ------------------------------------------------------------- Per pack

    def per_pack_summary(self) -> list[dict[str, Any]]:
        """One row per pack: SoC, SoH, current, max cell temp, min cell voltage,
        alert-state flag. Used by: /partials/pack_cards + /partials/energy_flow.

        Why: the pack card is the BESS operator's unit of attention — every
        abnormal cell ultimately belongs to a pack. A card-per-pack lets the
        operator see at a glance which of their 4 (or 40) packs is the outlier.

        Joins three sources in Python:
          - pack_readings (30s window avg) → SoC/SoH/current
          - last_cache('cell_readings')   → per-pack max temp, min voltage
          - alerts (15 min)               → per-pack alert counts
        """
        sqls = {
            "pack": (
                "SELECT pack_id, AVG(soc) AS soc, AVG(soh) AS soh, AVG(current_a) AS current_a "
                "FROM pack_readings WHERE time >= NOW() - INTERVAL '30 seconds' "
                "GROUP BY pack_id ORDER BY pack_id"
            ),
            "cell": (
                "SELECT pack_id, MAX(temperature_c) AS max_t, MIN(voltage) AS min_v "
                "FROM last_cache('cell_readings', 'cell_last') "
                "GROUP BY pack_id ORDER BY pack_id"
            ),
            "alerts": (
                "SELECT pack_id, severity, COUNT(*) AS n FROM alerts "
                "WHERE time >= NOW() - INTERVAL '15 minutes' GROUP BY pack_id, severity"
            ),
        }
        r = self._query_parallel(sqls)
        pack_rows = r["pack"]
        cell_rows = r["cell"]
        alert_rows = r["alerts"]

        cell_by_pack = {r["pack_id"]: r for r in cell_rows}
        alerts_by_pack: dict[str, dict[str, int]] = {}
        for r in alert_rows:
            alerts_by_pack.setdefault(r["pack_id"], {})[r["severity"]] = int(r["n"])

        results: list[dict[str, Any]] = []
        for p in pack_rows:
            pid = p["pack_id"]
            cell = cell_by_pack.get(pid, {})
            alerts = alerts_by_pack.get(pid, {})
            crit = alerts.get("critical", 0)
            warn = alerts.get("warn", 0)

            if crit > 0:
                state = "crit"
            elif warn > 0:
                state = "warn"
            else:
                state = "ok"

            max_t = float(cell.get("max_t") or 0.0)
            min_v = float(cell.get("min_v") or 0.0)
            current_a = float(p.get("current_a") or 0.0)
            # Rough pack power: current × 192 cells × ~3.7V nominal ÷ 1000 (kW).
            est_power_kw = current_a * 192 * 3.7 / 1000.0

            results.append(
                {
                    "pack_id": pid,
                    "soc": float(p.get("soc") or 0.0),
                    "soh": float(p.get("soh") or 0.0),
                    "current_a": current_a,
                    "power_kw": est_power_kw,
                    "max_t": max_t,
                    "min_v": min_v,
                    "state": state,
                    "crit": crit,
                    "warn": warn,
                }
            )
        return results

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
        return self._query_one(sql)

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
        return self._query_one(sql)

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
        return self._query_one(sql)

    # ------------------------------------------------------------------ Heatmap

    def cell_heatmap_latest(self, pack_id: str | None = None) -> list[dict[str, Any]]:
        """Latest voltage and temperature per cell, optionally filtered to one pack.

        Used by: /partials/heatmap (with optional ?pack_id=pack-N).
        Why: instant visual spot-check for any hot/low cell — the "at a glance"
        view every BESS operator wants. Backed by the Last Value Cache
        (`cell_last`) — an in-memory cache, so the cost is constant as the
        underlying `cell_readings` table grows. A single-row lookup is
        sub-millisecond; this query materializes 192 rows (one pack) in a
        few ms, or 768 rows (no filter) in ~5-20 ms — much faster than the
        equivalent ORDER BY time DESC scan against the historical table.

        Note on syntax: `last_cache(<table>, <cache_name>)` is a table-valued
        function. Arguments MUST be single-quoted strings. `cache_name` is
        omittable if the table has only one LVC.
        """
        where = ""
        if pack_id is not None:
            pid = validate_pack_id(pack_id)
            where = f"WHERE pack_id = '{pid}'"
        sql = (
            "SELECT pack_id, module_id, cell_id, voltage, temperature_c "
            f"FROM last_cache('cell_readings', 'cell_last') {where} "
            "ORDER BY pack_id, module_id, cell_id"
        )
        return self._query_one(sql)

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
        return self._query_one(sql)


_SAFE_WINDOW = re.compile(r"^\d{1,3}[smhd]$")


def _validate_window(window: str) -> str:
    if not isinstance(window, str) or not _SAFE_WINDOW.match(window):
        raise ValueError(f"unsafe window: {window!r}")
    unit = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days"}[window[-1]]
    return f"{int(window[:-1])} {unit}"

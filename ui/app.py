"""FastAPI app. Serves the BESS overview page and HTMX partials.

All SQL lives in ui/queries.py. Routes here are thin adapters.
"""

from __future__ import annotations

import json
import os
import time
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from ui.queries import Queries, validate_pack_id


def _timed(fn):
    """Wrap a callable: return (result, elapsed_ms, [(name, ms), ...]).

    Resets the per-request query store via `_queries.begin()` first; reads
    `query_timings()` afterwards. Threadsafe because Queries tracks state
    in a per-thread (per-request) container that pool workers append to
    under a lock.
    """
    _queries.begin()
    t0 = time.perf_counter()
    result = fn()
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return result, elapsed_ms, list(_queries.query_timings())


def _read_token() -> str:
    """Prefer INFLUX_TOKEN env var; fall back to the JSON token file."""
    from pathlib import Path

    if tok := os.environ.get("INFLUX_TOKEN"):
        return tok
    path = os.environ.get("INFLUX_TOKEN_FILE")
    if not path:
        raise RuntimeError("set INFLUX_TOKEN or INFLUX_TOKEN_FILE")
    return json.loads(Path(path).read_text())["token"]


INFLUX_URL = os.environ.get("INFLUX_URL", "http://influxdb3:8181")
INFLUX_DB = os.environ.get("INFLUX_DB", "bess")
INFLUX_TOKEN = _read_token()


class _HttpClient:
    """Minimal adapter exposing .query(sql, database) for Queries."""

    def __init__(self, url: str, token: str) -> None:
        self._url = url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {token}"}
        self._c = httpx.Client(timeout=10.0)

    def query(self, sql: str, database: str) -> list[dict[str, Any]]:
        r = self._c.post(
            f"{self._url}/api/v3/query_sql",
            headers={**self._headers, "Content-Type": "application/json"},
            json={"db": database, "q": sql, "format": "json"},
        )
        r.raise_for_status()
        return r.json()


app = FastAPI(title="BESS Reference")
app.mount("/static", StaticFiles(directory="ui/static"), name="static")
templates = Jinja2Templates(directory="ui/templates")

_client = _HttpClient(INFLUX_URL, INFLUX_TOKEN)
_queries = Queries(_client, database=INFLUX_DB)

# Cache-bust local CSS/JS — recomputed on container start (each `make up`).
_ASSET_VERSION = str(int(time.time()))


@app.get("/", response_class=HTMLResponse)
def overview(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "overview.html",
        {
            "poll_kpi_ms": int(os.environ.get("UI_POLL_KPI_MS", "2000")),
            "poll_chart_ms": int(os.environ.get("UI_POLL_CHART_MS", "5000")),
            "poll_state_ms": int(os.environ.get("UI_POLL_STATE_MS", "1000")),
            "asset_version": _ASSET_VERSION,
        },
    )


def _partial_ctx(elapsed_ms: float, timings: list[tuple[str, float]]) -> dict[str, Any]:
    """Common timing context every partial template gets."""
    return {
        "elapsed_ms": elapsed_ms,
        "n_queries": len(timings),
        "timings": timings,  # list of (name, ms) tuples
    }


@app.get("/partials/kpi", response_class=HTMLResponse)
def partial_kpi(request: Request) -> HTMLResponse:
    (kpi, sparks), elapsed_ms, timings = _timed(
        lambda: (_queries.kpi_summary(), _queries.kpi_sparklines())
    )
    return templates.TemplateResponse(
        request,
        "partials/_kpi_row.html",
        {"kpi": kpi, "sparks": sparks, **_partial_ctx(elapsed_ms, timings)},
    )


@app.get("/partials/site_state", response_class=HTMLResponse)
def partial_site_state(request: Request) -> HTMLResponse:
    state, elapsed_ms, timings = _timed(_queries.site_state)
    return templates.TemplateResponse(
        request,
        "partials/_site_state.html",
        {"s": state, **_partial_ctx(elapsed_ms, timings)},
    )


@app.get("/partials/pack_cards", response_class=HTMLResponse)
def partial_pack_cards(request: Request) -> HTMLResponse:
    packs, elapsed_ms, timings = _timed(_queries.per_pack_summary)
    return templates.TemplateResponse(
        request,
        "partials/_pack_cards.html",
        {"packs": packs, **_partial_ctx(elapsed_ms, timings)},
    )


@app.get("/partials/energy_flow", response_class=HTMLResponse)
def partial_energy_flow(request: Request) -> HTMLResponse:
    (state, packs), elapsed_ms, timings = _timed(
        lambda: (_queries.site_state(), _queries.per_pack_summary())
    )
    return templates.TemplateResponse(
        request,
        "partials/_energy_flow.html",
        {"s": state, "packs": packs, **_partial_ctx(elapsed_ms, timings)},
    )


@app.get("/partials/chart/voltage", response_class=HTMLResponse)
def partial_chart_voltage(request: Request) -> HTMLResponse:
    rows, elapsed_ms, timings = _timed(
        lambda: _queries.pack_min_cell_voltage("pack-0", window="15m")
    )
    return _chart_partial(
        request,
        "chart-voltage",
        "pack-0 min cell V",
        [r["t"] for r in rows],
        [r["min_v"] for r in rows],
        stroke="#39ff88",
        elapsed_ms=elapsed_ms,
        n_queries=len(timings),
    )


@app.get("/partials/chart/temperature", response_class=HTMLResponse)
def partial_chart_temperature(request: Request) -> HTMLResponse:
    rows, elapsed_ms, timings = _timed(
        lambda: _queries.pack_max_cell_temperature("pack-0", window="15m")
    )
    return _chart_partial(
        request,
        "chart-temp",
        "pack-0 max cell °C",
        [r["t"] for r in rows],
        [r["max_t"] for r in rows],
        stroke="#ffbb33",
        elapsed_ms=elapsed_ms,
        n_queries=len(timings),
    )


@app.get("/partials/chart/inverter", response_class=HTMLResponse)
def partial_chart_inverter(request: Request) -> HTMLResponse:
    rows, elapsed_ms, timings = _timed(lambda: _queries.inverter_power(window="30m"))
    return _chart_partial(
        request,
        "chart-inverter",
        "inverter kW · 30m",
        [r["t"] for r in rows],
        [r["p"] for r in rows],
        stroke="#40d0ff",
        elapsed_ms=elapsed_ms,
        n_queries=len(timings),
    )


@app.get("/partials/heatmap", response_class=HTMLResponse)
def partial_heatmap(request: Request, pack_id: str = "pack-0") -> HTMLResponse:
    try:
        validate_pack_id(pack_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    rows, elapsed_ms, timings = _timed(lambda: _queries.cell_heatmap_latest(pack_id=pack_id))
    return templates.TemplateResponse(
        request,
        "partials/_heatmap.html",
        {"cells": rows, "pack_id": pack_id, **_partial_ctx(elapsed_ms, timings)},
    )


@app.get("/partials/alerts", response_class=HTMLResponse)
def partial_alerts(request: Request) -> HTMLResponse:
    rows, elapsed_ms, timings = _timed(lambda: _queries.recent_alerts(limit=20))
    return templates.TemplateResponse(
        request,
        "partials/_alerts.html",
        {"alerts": rows, **_partial_ctx(elapsed_ms, timings)},
    )


@app.get("/api/pack_health")
def api_pack_health(pack_id: str) -> JSONResponse:
    try:
        validate_pack_id(pack_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    r = httpx.get(
        f"{INFLUX_URL}/api/v3/engine/pack_health",
        params={"pack_id": pack_id},
        headers={"Authorization": f"Bearer {INFLUX_TOKEN}"},
        timeout=5.0,
    )
    r.raise_for_status()
    return JSONResponse(r.json())


def _to_unix_seconds(ts: Any) -> float:
    """Coerce timestamps returned by /api/v3/query_sql to float seconds.

    InfluxDB 3 returns ISO strings for date_bin() output, raw ns ints for
    `time` columns, and occasionally already-converted values. Handle all."""
    if isinstance(ts, (int, float)):
        # If it looks like nanoseconds, convert.
        return ts / 1e9 if ts > 1e14 else float(ts)
    if isinstance(ts, str):
        from datetime import datetime

        return datetime.fromisoformat(ts.rstrip("Z")).timestamp()
    return 0.0


def _chart_partial(
    request: Request,
    chart_id: str,
    title: str,
    timestamps: list,
    values: list,
    stroke: str = "#39ff88",
    elapsed_ms: float | None = None,
    n_queries: int = 1,
) -> HTMLResponse:
    t_seconds = [_to_unix_seconds(t) for t in timestamps]
    v_floats = [float(v) if v is not None else None for v in values]
    return templates.TemplateResponse(
        request,
        "partials/_chart.html",
        {
            "chart_id": chart_id,
            "title": title,
            "stroke": stroke,
            "payload": json.dumps(
                {"t": t_seconds, "v": v_floats, "stroke": stroke, "elapsed_ms": elapsed_ms}
            ),
            "elapsed_ms": elapsed_ms,
        },
    )

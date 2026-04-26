# Architecture

This document is the deep-dive companion to the `README.md`. Read the README
first for the quickstart and headline story; read this for schema decisions,
why they are the way they are, and how to scale this pattern to production.

## Table of contents

1. Domain model
2. Schema
3. Why these tables and tags
4. Processing Engine triggers
5. Enterprise features used
6. Token bootstrap (admin token flow)
7. UI data flow
8. Security notes
9. Scaling to production
10. Extending the plugins
11. Known gotchas

## 1. Domain model

A **site** contains **packs**. Each pack has 16 modules; each module has 12
cells. Default demo scale: 1 site × 4 packs × 192 cells/pack = 768 cells. Each
cell emits voltage and temperature; each pack emits current, SoC, SoH; the
site's inverter emits power.

## 2. Schema

See `influxdb/schema.md` for the table-by-table reference. The shape is:

- `cell_readings`: one row per cell per tick. Tags: site, pack_id, module_id,
  cell_id. Fields: voltage, temperature_c.
- `pack_readings`: one row per pack per tick. Tags: site, pack_id. Fields:
  current_a, soc, soh.
- `inverter_readings`: one row per site per tick. Tags: site. Fields: power_kw.
- `alerts`: emitted by the WAL trigger plugin. Tags: source, severity, pack_id.
  Fields: reason (string), value (float64).
- `pack_rollup_1h`: emitted by the scheduled trigger plugin. Tags: pack_id.
  Fields: min_voltage, max_temperature_c, avg_current_a, last_soc, last_soh,
  sample_count.

## 3. Why these tables and tags

**Splitting cell and pack readings into separate tables** rather than a single
wide table: the rate per entity differs (cells update per tick; pack SoC/SoH
evolve slowly), and schemas for each are genuinely different. Merging them
would force NULL-heavy rows or a measurement-style type column, both of which
fight InfluxDB's columnar layout.

**`cell_id` as a tag, not a field**: we filter and group on `cell_id`
constantly ("show me cell X's history", "group by cell"). Tags are indexed;
fields are not. High cardinality is fine in InfluxDB 3.

**Pack-level rollups in a separate table (`pack_rollup_1h`)**: the daily
scheduled trigger writes these. The UI and downstream consumers (e.g.,
reporting tools) can query the rollup directly without re-aggregating raw
readings. This is the "materialized downsample" pattern — explicit, auditable,
deletable.

## 4. Processing Engine triggers

| Name | Type | Plugin | Binding | What it does |
|------|------|--------|---------|---------------|
| `thermal_runaway` | WAL | `wal_thermal_runaway.py` | `table:cell_readings`, args=`threshold=70` | Writes an `alerts` row whenever a cell > 70 °C. |
| `soh_daily` | Schedule | `schedule_soh_daily.py` | `cron:0 5 0 * * *` (00:05:00 UTC daily) | Writes per-pack daily rollup to `pack_rollup_1h`. |
| `pack_health` | Request | `request_pack_health.py` | `request:pack_health` | HTTP GET at `/api/v3/engine/pack_health` returning latest pack status + most recent alert. |

All three are registered on first boot by `influxdb/init.sh`. The plugin files
themselves are idempotent: safe to restart, no state stored outside InfluxDB.

### Plugin conventions (important gotchas)

- **`LineBuilder` is injected, not imported.** Do NOT do `from influxdb3_local
  import LineBuilder`. The Processing Engine injects `LineBuilder` into the
  plugin module's globals before exec'ing. A try/except ImportError fallback
  that assigns `LineBuilder = None` actively breaks the runtime because that
  None shadows the engine's real injection.
- **Cron strings are 6-field**, not 5-field: `<sec> <min> <hour> <dom> <mon>
  <dow>`. So "daily at 00:05:00" is `cron:0 5 0 * * *`, not `cron:5 0 * * *`.
- **CLI flag:** `--path` (path to plugin file), not `--plugin-filename`.
- **Request triggers live at `GET /api/v3/engine/<trigger-name>`**, using the
  same Bearer token as the main API.

## 5. Enterprise features used

- **Explicit table creation** (`/api/v3/configure/table`): `init.sh` declares
  every BESS table — `cell_readings`, `pack_readings`, `inverter_readings`,
  `alerts` — up front via the configure-table API (CLI form: `influxdb3
  create table <name> --database bess --tags ... --fields name:type,...`).
  This is necessary because the LVC/DVC create calls and the WAL trigger
  binding all need their target table to exist in the catalog at create
  time, and on a fresh data volume nothing has been written yet. An older
  version of `init.sh` worked around this by writing a sentinel row at
  timestamp `1` with `__init` tag values; pre-creating the table is the
  supported way to do it. See `influxdb/schema.md` for the full schema and
  the rationale.
- **Processing Engine**: three triggers (above).
- **Last Value Cache** (`cell_last`): configured on `cell_readings`. Read via
  the table-valued function `last_cache('cell_readings', 'cell_last')`.
  Returns exactly one row per unique tag set with the latest field values —
  768 rows/poll at default scale for this repo. Used by the UI's cell-heatmap
  query. The cache lives in memory and is updated as writes land, so cost
  stays flat as `cell_readings` grows. A single-row lookup is sub-millisecond;
  materializing all 768 rows for the heatmap measures ~5–20 ms (cost is
  serializing the result, not finding it). Compare to the equivalent
  `SELECT … FROM cell_readings ORDER BY time DESC` against the underlying
  table, which scans recent data and runs an order of magnitude slower.

  ```sql
  SELECT pack_id, module_id, cell_id, voltage, temperature_c
  FROM last_cache('cell_readings', 'cell_last')
  ORDER BY pack_id, module_id, cell_id
  ```

  Arguments must be single-quoted strings. The `cache_name` argument is
  omittable if only one LVC exists for the table.
- **Distinct Value Cache** (`cell_id_distinct`): configured on
  `cell_readings.cell_id`. Read via `distinct_cache('cell_readings',
  'cell_id_distinct')` following the same pattern.

## 6. Token bootstrap (admin token flow)

Getting an admin token into a fresh Enterprise server is not entirely obvious.
The compose stack handles it with a one-shot `token-bootstrap` service that
runs before the main `influxdb3` container:

1. `token-bootstrap`: `influxdb3 create token --admin --offline
   --output-file /var/lib/influxdb3/.bess-operator-token` on a shared volume.
2. `influxdb3`: starts with `--admin-token-file
   /var/lib/influxdb3/.bess-operator-token` — the server adopts the offline-
   generated token as its admin.
3. `influxdb3-init`: reads the token and uses it (via `cli --host URL --token
   <tok>`) to create the database, caches, and triggers.
4. `simulator` and `ui`: read the token from the same shared volume.

Why not use the admin-token recovery endpoint? Because `influxdb3 create token
--admin --regenerate --host http://...:8182` only **regenerates** existing
admin tokens, not creates the first one. The recovery endpoint returns a 500
"missing admin token, cannot update" error against a fresh server.

The recovery endpoint (still enabled via `--admin-token-recovery-http-bind
0.0.0.0:8182`) is useful for recovering a lost admin token later.

## 7. UI data flow

Browser loads the Jinja2 shell at `/`. HTMX polls partial endpoints; each
partial calls a named function in `ui/queries.py`, runs SQL against InfluxDB 3
via the HTTP API, and renders a Jinja2 fragment. Charts return a JSON
payload in a script-tag inside a hidden sibling span; a small `app.js`
listens for `htmx:afterSwap` and feeds uPlot. Chart canvas containers are
never swapped, so uPlot's canvas survives re-polls.

### Layout and partials

The dashboard is a control-room-style console. Each region is driven by an
HTMX partial so poll cadences can differ (1s for state, 2s for KPIs/pack
cards/alerts, 5s for charts/heatmap):

| Region | Partial route | Query | Why |
|--------|---------------|-------|-----|
| Site-state banner (CHARGING / DISCHARGING / IDLE / ALARM) | `/partials/site_state` | `site_state()` | One-glance "what is the site doing, and is it OK?" — mode is derived from avg pack current, with critical alerts overriding to ALARM. |
| KPI strip with 15-min SVG sparklines | `/partials/kpi` | `kpi_summary()` + `kpi_sparklines()` | Context beats a single number; trend tells the operator up/down/flat at a glance. |
| Energy-flow schematic (GRID ⇄ INVERTER ⇄ 4 PACKS) with animated flow dots | `/partials/energy_flow` | `site_state()` + `per_pack_summary()` | Direction of power is a first-class signal in BESS — animate it. |
| Per-pack status cards (SoC ring, SoH bar, pack kW, max °C, min V, alert state) | `/partials/pack_cards` | `per_pack_summary()` | The pack is the BESS operator's unit of attention. |
| Inverter power / pack-0 voltage / pack-0 temperature charts | `/partials/chart/{inverter,voltage,temperature}` | `inverter_power()`, `pack_min_cell_voltage()`, `pack_max_cell_temperature()` | Live traces at different cadences (30s vs 1m bins). |
| Pack-tabbed cell heatmap (192 cells = 16 modules × 12 cells, cool-to-hot gradient) | `/partials/heatmap?pack_id=` | `cell_heatmap_latest(pack_id=)` | One pack at a time is legible — 768 cells flat is noise. Backed by the LVC. |
| Event log | `/partials/alerts` | `recent_alerts()` | Audit of anomalies caught by the WAL trigger. |
| Request-trigger diagnostics | `/api/pack_health` (browser → UI → Processing Engine) | direct proxy | "Build apps on top of the Processing Engine" story. |

Client-side glue (`ui/static/app.js`) covers three things beyond uPlot: a
heatmap hover tooltip (reads `data-*` attributes the server rendered), a
pack-tab selector that fires a `pack-change` body event and lets HTMX's
`hx-vals='js:{pack_id: bess.currentPack()}'` re-fetch the heatmap, and a UTC
header clock.

The Request-trigger diagnostics panel calls `/api/pack_health` on the UI
backend, which proxies to the Processing Engine's Request trigger endpoint.
The same endpoint is callable via `curl` (see `CLI_EXAMPLES.md` §
`pack-health-api`).

### TemplateResponse signature (Starlette ≥ 0.35)

Routes must use `templates.TemplateResponse(request, "name.html", context)` —
not the old `templates.TemplateResponse("name.html", {"request": request,
...})`. The old form triggers `TypeError: unhashable type: dict` in modern
Starlette.

## 8. Security notes

This is a reference architecture — the defaults prioritize readability, not
hardening. If you adapt it:

- The operator token is stored on a named Docker volume and read by the
  simulator/UI. In production use a secret manager (Vault, AWS Secrets
  Manager, GCP Secret Manager, Kubernetes secrets).
- The Request trigger takes `pack_id` as a query parameter and we interpolate
  it into SQL. The UI validates `pack_id` against a strict regex before
  proxying. If you expose the endpoint directly without a validating proxy,
  add the same regex inside the plugin.
- The admin-token recovery endpoint is enabled on `0.0.0.0:8182`. In
  production, bind it to `127.0.0.1` or disable entirely.
- CORS and auth on the UI are left open for local demo use.

## 9. Scaling to production

This repo uses a single InfluxDB 3 Enterprise node with a local-file object
store. To productionize:

- **Object store**: switch `--object-store` to `s3|google|azure` and provide
  bucket/credentials via env. The compose file becomes a Helm chart.
- **Clustering**: split into `ingest`, `query`, and `compact` nodes. See the
  `influxdb3-ref-network-telemetry` repo for the clustered shape.
- **Retention/TSM rollups**: the schedule trigger already writes a daily
  rollup. Add a second trigger that deletes `cell_readings` older than N days
  and the full-resolution footprint stays bounded.
- **Auth**: issue per-service tokens with scoped permissions (`read` for UI,
  `read,write` for simulator).
- **Observability**: scrape `http://<influxdb>:8181/metrics` with Prometheus.

## 10. Extending the plugins

- Add a voltage-drop detector to `wal_thermal_runaway.py` or create
  `plugins/wal_cell_drift.py`. Emit to the same `alerts` table with
  `reason="cell_drift"`.
- Make the schedule interval configurable via `--trigger-arguments` instead of
  a hard-coded cron.
- Add a new Request trigger for `site_health` aggregating all pack statuses.

## 11. Known gotchas

See the plan amendments at
`docs/superpowers/plans/2026-04-23-bess-pilot.md` for the full 17-item list
uncovered during Checkpoint #1 and #2 live validation. The most important:

- **`--columns` (plural)** not `--column` for distinct caches.
- **Pre-create tables before creating caches or trigger bindings.** The
  LVC/DVC create calls and the WAL trigger's `table:cell_readings` binding
  fail on a fresh data volume because the table doesn't exist yet. Use
  `influxdb3 create table` (POST `/api/v3/configure/table`) in `init.sh`
  to declare each table's tags and field types up front. `--tags` is
  space-separated (`--tags site pack_id`); `--fields` is comma-separated
  `name:type` (`--fields voltage:float64,temperature_c:float64`). Valid
  types: `int64`, `uint64`, `float64`, `utf8`, `bool`.
- **`curl -s --max-time 2 -o /dev/null /health`** (not `curl -sf`) because the
  Enterprise `/health` endpoint requires auth and returns 401 for unauth'd
  probes.
- **`influxdb3` CLI flags `--host` and `--token` go on the subcommand**, not
  the top-level `influxdb3` invocation.
- **Processing Engine requires a writable virtual env location.** Default is
  `/plugins/.venv` which collides with a read-only `./plugins` bind mount.
  Point `--virtual-env-location` at a writable path in the data volume.
- **`INFLUXDB3_UNSET_VARS=LOG_FILTER`** silences the legacy `LOG_FILTER` env
  deprecation warning baked into the `influxdb:3-enterprise` image.

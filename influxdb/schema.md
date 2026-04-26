# BESS schema

This file documents the BESS demo's InfluxDB 3 schema. The `init.sh` script
declares each table explicitly via `/api/v3/configure/table` (the HTTP endpoint
behind `influxdb3 create table`) before creating the Last/Distinct caches and
registering the Processing Engine triggers. See [Pre-creating tables](#pre-creating-tables)
below for why we don't rely on implicit table creation from the first write.

## Tables

| Table | Tags | Fields | Source |
|-------|------|--------|--------|
| `cell_readings` | site, pack_id, module_id, cell_id | voltage (f64), temperature_c (f64) | simulator |
| `pack_readings` | site, pack_id | current_a (f64), soc (f64), soh (f64) | simulator |
| `inverter_readings` | site | power_kw (f64) | simulator |
| `alerts` | source, severity, pack_id | reason (string), value (f64) | plugins |
| `pack_rollup_1h` | pack_id | min_voltage, max_temperature_c, avg_current_a, last_soc, last_soh (f64), sample_count (i64) | schedule plugin |

## Pre-creating tables

InfluxDB 3 will create a table on the first line-protocol write — but several
things in this stack reference tables by name *before* any data has been
written:

- `influxdb3 create last_cache` and `create distinct_cache` need their target
  table to already exist.
- A WAL trigger bound to `table:cell_readings` needs `cell_readings` in the
  catalog at trigger-create time.
- UI queries that poll on a 1-2 s cadence run against `alerts` long before the
  WAL plugin has any reason to write a row.

The fix is to call `POST /api/v3/configure/table` in `init.sh` for every table
the rest of the bootstrap depends on, declaring the tag set and field types
up front. The CLI form (used by `init.sh`) is:

```bash
influxdb3 create table cell_readings \
  --database bess \
  --tags site pack_id module_id cell_id \
  --fields voltage:float64,temperature_c:float64
```

`--tags` takes a space-separated list; `--fields` takes a comma-separated list
of `name:type` pairs. Valid types are `int64`, `uint64`, `float64`, `utf8`,
and `bool`. The call is treated as idempotent in `init.sh` — re-running it
against an existing table returns 409 / "already exists", which is logged and
ignored.

> An older version of this script worked around the implicit-creation
> requirement by writing one "sentinel" row per table at timestamp `1` with
> a tag value of `__init` (outside any UI time window, so the row was
> invisible to normal queries). Pre-creating the table via the configure API
> is strictly better: tables become real catalog objects with declared
> schema, and there is no fake row to explain to anyone reading the data.

## Caches

The LVC and DVC are created **after** their target table is declared via
`/api/v3/configure/table`. If the table doesn't exist yet, the cache create
call fails with a "table not found" error.

- **Last Value Cache** on `cell_readings` keyed by (site, pack_id, module_id, cell_id) — in-memory cache that serves the UI's per-cell latest-reading heatmap. A single-row lookup is sub-millisecond; the full 768-row scan runs in ~5–20 ms regardless of how much history `cell_readings` accumulates.
- **Distinct Value Cache** on `cell_readings.cell_id` — serves fast cell-inventory queries and tag-completion in queries.

## Retention

No retention policy in the demo — the simulator writes at a modest rate and we want
readers to see accumulated history. For production, see ARCHITECTURE.md §"Scaling to
production".

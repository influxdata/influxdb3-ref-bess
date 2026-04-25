# BESS schema

This file documents the BESS demo's InfluxDB 3 schema. It is descriptive — the actual
tables are created implicitly by the first write. The `init.sh` script creates the
database, an operator token, and the Last/Distinct caches.

## Tables

| Table | Tags | Fields | Source |
|-------|------|--------|--------|
| `cell_readings` | site, pack_id, module_id, cell_id | voltage (f64), temperature_c (f64) | simulator |
| `pack_readings` | site, pack_id | current_a (f64), soc (f64), soh (f64) | simulator |
| `inverter_readings` | site | power_kw (f64) | simulator |
| `alerts` | source, severity, pack_id | reason (string), value (f64) | plugins |
| `pack_rollup_1h` | pack_id | min_voltage, max_temperature_c, avg_current_a, last_soc, last_soh (f64), sample_count (i64) | schedule plugin |

## Caches

- **Last Value Cache** on `cell_readings` keyed by (site, pack_id, module_id, cell_id) — in-memory cache that serves the UI's per-cell latest-reading heatmap. A single-row lookup is sub-millisecond; the full 768-row scan runs in ~5–20 ms regardless of how much history `cell_readings` accumulates.
- **Distinct Value Cache** on `cell_readings.cell_id` — serves fast cell-inventory queries and tag-completion in queries.

## Retention

No retention policy in the demo — the simulator writes at a modest rate and we want
readers to see accumulated history. For production, see ARCHITECTURE.md §"Scaling to
production".

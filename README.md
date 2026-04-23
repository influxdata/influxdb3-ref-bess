# influxdb3-ref-bess

Reference architecture: **InfluxDB 3 Enterprise for Battery Energy Storage Systems**.

Runnable in two minutes with `docker compose`. Demonstrates the Processing
Engine (WAL + Schedule + Request triggers), Last Value Cache, Distinct Value
Cache, and a custom FastAPI + HTMX + uPlot dashboard over simulated BESS
telemetry (4 packs × 192 cells).

```mermaid
flowchart LR
  subgraph host[Host machine]
    direction LR
    sim["simulator<br/>(Python)"]
    boot["token-bootstrap<br/>(one-shot)"]
    inf["InfluxDB 3<br/>Enterprise<br/>+ plugins"]
    init["influxdb3-init<br/>(DB, caches,<br/>triggers)"]
    ui["UI<br/>(FastAPI+HTMX)"]
    scn["scenarios<br/>(on-demand)"]
  end
  browser([user browser])

  browser -- :8080 --> ui
  browser -- :8181 API --> inf
  boot -. creates admin token .-> inf
  init -- init sequence --> inf
  sim -- line protocol --> inf
  ui -- SQL (read) --> inf
  ui -- /api/pack_health --> inf
  scn -- line protocol --> inf
  inf -. WAL trigger .-> inf
  inf -. Schedule trigger .-> inf
  inf -. Request trigger .-> inf
```

(Source: [`diagrams/architecture.mmd`](diagrams/architecture.mmd) — GitHub renders the block above natively.)

## What's in this repo

| File / directory | Purpose |
|------------------|---------|
| `docker-compose.yml` | Token bootstrap + InfluxDB 3 Enterprise + init + simulator + UI + scenarios. |
| `simulator/` | Python simulator producing pack/cell/inverter telemetry. |
| `simulator/scenarios/` | Curated event injectors: `thermal_runaway`, `cell_drift`. |
| `plugins/` | Three Processing Engine plugins: WAL (`wal_thermal_runaway`), Schedule (`schedule_soh_daily`), Request (`request_pack_health`). |
| `ui/` | FastAPI + HTMX + uPlot dashboard — KPIs, charts, heatmap, alerts, Request-trigger panel. |
| `influxdb/init.sh` | Idempotent: creates DB, caches, triggers on first boot. |
| `tests/` | Plugin unit tests + smoke test. |
| `ARCHITECTURE.md` | Schema decisions, scaling notes, all the gotchas. |
| `SCENARIOS.md` | Curated scenarios explained. |
| `CLI_EXAMPLES.md` | Curated `influxdb3` CLI commands. |
| `FOR_MAINTAINERS.md` | CI license-volume refresh notes. |

## Five-minute quickstart

```bash
make up
# On first run, enter your email when prompted. Click the validation link
# in the email. The stack finishes starting automatically once validated.

# Open http://localhost:8080 — dashboard populates within ~5 seconds.

# Fire a scenario to light up the Processing Engine:
make scenario name=thermal_runaway

# Query the recent alerts the plugin produced:
make query sql="SELECT time, pack_id, value FROM alerts ORDER BY time DESC LIMIT 5"

# Or drop into the CLI shell with TOKEN pre-exported:
make cli
# then: iql 'SELECT COUNT(*) FROM cell_readings'
```

Stop and preserve data: `make down`
Stop and wipe data (re-validate next time): `make clean`

## Makefile targets

| Target | Purpose |
|--------|---------|
| `make up` | Prompt for license email, write `.env`, start the full stack. |
| `make down` | Stop services, keep data volume. |
| `make clean` | Stop + drop data volume (license must be re-validated). |
| `make logs` | Tail all service logs. |
| `make ps` | Show service status. |
| `make cli` | Shell into influxdb3 container with `TOKEN` pre-exported and `iql` alias. |
| `make cli-example name=<foo>` | Run a named curated CLI example from `CLI_EXAMPLES.md`. |
| `make query sql='<SQL>'` | One-shot query with the operator token. |
| `make scenario name=<foo>` | Run a scenario (e.g. `thermal_runaway`). |
| `make scenario-list` | List available scenarios. |
| `make test` | Run unit tests. |
| `make lint` / `make format` | ruff. |

## Requirements

- Docker Desktop or Docker Engine with Compose v2.
- An email address you can click a validation link for (InfluxDB 3 Enterprise
  trial licenses require one-time email verification).
- ~6 GB free disk for the Docker images and a local data volume.

## How to read the code

- `plugins/` — three short Python files showing the three Processing Engine
  trigger types.
- `ui/queries.py` — every query that matters for BESS, with docstrings
  explaining why each is the right query for this domain.
- `simulator/signals.py` — the domain model in code (pack, cell, inverter
  shapes and realistic signal generators).
- `influxdb/init.sh` — the exact CLI commands for creating a BESS database,
  caches, and triggers. Copy and adapt.

## Part of

The [InfluxDB 3 Reference Architectures](https://github.com/influxdata/influxdb3-reference-architectures)
portfolio. Other verticals: IIoT, Network Telemetry, Renewables, EV Charging,
Fleet Telematics, Data Center, Oil & Gas.

## License

Apache 2.0 — see `LICENSE`.

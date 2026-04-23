# Scenarios

Curated events that inject specific conditions into the running simulator.
Each scenario exists to demonstrate a Processing Engine trigger firing.

List available scenarios:

    make scenario-list

Run a scenario (against a running `make up` stack):

    make scenario name=<scenario>

---

## thermal_runaway

**What it does:** Ramps cell `pack-0/mod-3/cell-5` temperature from 28 °C at
2 °C/s until it reaches 80 °C, then holds for 60 seconds.

**What you should see:**

- The `wal_thermal_runaway` WAL trigger fires on every write batch.
- Once `temperature_c > 70`, the plugin writes one row to `alerts` per batch
  with `reason=thermal_runaway`, `severity=critical`, `value=<temp>`.
- The UI's "Recent alerts" panel populates within the next 2-second poll.
- The heatmap cell for `pack-0/mod-3/cell-5` turns red.

**Verify via CLI:**

```bash
make query sql="SELECT time, pack_id, value FROM alerts ORDER BY time DESC LIMIT 5"
```

**Where the code lives:** `simulator/scenarios/thermal_runaway.py`,
`plugins/wal_thermal_runaway.py`.

---

## cell_drift

**What it does:** Drifts cell `pack-1/mod-0/cell-8` voltage downward from
3.7 V by 0.02 V/s until it falls below 3.1 V.

**What you should see:**

- The "Pack voltage — min cell per minute" chart on the UI dips for
  `pack-1` as the drift progresses.
- No alert fires from the current WAL plugin (voltage-drop detection is
  intentionally left as an exercise — see ARCHITECTURE.md §"Extending the
  plugins").

**Verify via CLI:**

```bash
make query sql="SELECT MIN(voltage) FROM cell_readings WHERE cell_id = 'cell-8' AND pack_id = 'pack-1' AND time >= NOW() - INTERVAL '5 minutes'"
```

**Where the code lives:** `simulator/scenarios/cell_drift.py`.

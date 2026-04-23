"""WAL trigger: emit an alert row whenever any cell's temperature exceeds a threshold.

Binding: table=cell_readings, args={"threshold": "70"}
Fires on: every write batch to cell_readings.
Side effects: writes one row to `alerts` per over-threshold cell in the batch.
"""

# LineBuilder is injected into this module's globals by the Processing Engine
# runtime; do NOT import it. An earlier "try/except ImportError: LineBuilder =
# None" fallback actively bit us — the engine injects the real LineBuilder
# before exec'ing this file, then the except clause ran and clobbered it with
# None. Tests attach a fake via monkeypatch.setattr(..., raising=False).


def process_writes(influxdb3_local, table_batches, args=None):
    threshold = float((args or {}).get("threshold", "70"))
    for batch in table_batches:
        if batch["table_name"] != "cell_readings":
            continue
        for row in batch["rows"]:
            temp = row.get("temperature_c")
            if temp is None or temp <= threshold:
                continue
            influxdb3_local.info(
                f"thermal_runaway: {row.get('pack_id')}/{row.get('module_id')}/"
                f"{row.get('cell_id')} @ {temp:.1f}°C"
            )
            lb = (
                LineBuilder("alerts")
                .tag("source", "wal_thermal_runaway")
                .tag("severity", "critical")
                .tag("pack_id", str(row.get("pack_id", "")))
                .string_field("reason", "thermal_runaway")
                .float64_field("value", float(temp))
            )
            influxdb3_local.write(lb)

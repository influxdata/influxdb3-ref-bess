"""WAL trigger: emit an alert row whenever any cell's temperature exceeds a threshold.

Binding: table=cell_readings, args={"threshold": "70"}
Fires on: every write batch to cell_readings.
Side effects: writes one row to `alerts` per over-threshold cell in the batch.
"""

# LineBuilder is provided by the Processing Engine runtime. We import via a try
# so unit tests can monkeypatch a fake `LineBuilder` symbol without needing the
# engine installed.
try:  # pragma: no cover
    from influxdb3_local import LineBuilder  # type: ignore
except ImportError:  # pragma: no cover
    LineBuilder = None  # injected by tests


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
            lb = (LineBuilder("alerts")
                  .tag("source", "wal_thermal_runaway")
                  .tag("severity", "critical")
                  .tag("pack_id", str(row.get("pack_id", "")))
                  .string_field("reason", "thermal_runaway")
                  .float64_field("value", float(temp)))
            influxdb3_local.write(lb)

"""Schedule trigger: daily SoH/SoC rollup per pack.

Binding: cron="5 0 * * *", args={}
Runs: once daily at 00:05 UTC.
Side effects: writes one row to `pack_rollup_1h` per pack covering the prior 24h.
"""

# LineBuilder is injected into module globals by the Processing Engine runtime;
# do NOT import it. Tests attach a fake via
# `monkeypatch.setattr(mod, "LineBuilder", FakeLineBuilder, raising=False)`.

ROLLUP_SQL = """
SELECT
  p.pack_id AS pack_id,
  MIN(c.voltage) AS min_voltage,
  MAX(c.temperature_c) AS max_temperature_c,
  AVG(p.current_a) AS avg_current_a,
  (SELECT soc FROM pack_readings WHERE pack_id = p.pack_id
     AND time <= NOW() ORDER BY time DESC LIMIT 1) AS last_soc,
  (SELECT soh FROM pack_readings WHERE pack_id = p.pack_id
     AND time <= NOW() ORDER BY time DESC LIMIT 1) AS last_soh,
  COUNT(*) AS sample_count
FROM pack_readings p
LEFT JOIN cell_readings c ON c.pack_id = p.pack_id
WHERE p.time >= NOW() - INTERVAL '24 hours'
GROUP BY p.pack_id
"""


def process_scheduled_call(influxdb3_local, call_time, args=None):
    rows = influxdb3_local.query(ROLLUP_SQL)
    influxdb3_local.info(f"soh_daily rollup: {len(rows)} packs, call_time={call_time}")
    for r in rows:
        lb = (
            LineBuilder("pack_rollup_1h")
            .tag("pack_id", str(r["pack_id"]))
            .float64_field("min_voltage", float(r["min_voltage"]))
            .float64_field("max_temperature_c", float(r["max_temperature_c"]))
            .float64_field("avg_current_a", float(r["avg_current_a"]))
            .float64_field("last_soc", float(r["last_soc"]))
            .float64_field("last_soh", float(r["last_soh"]))
            .int64_field("sample_count", int(r["sample_count"]))
        )
        influxdb3_local.write(lb)

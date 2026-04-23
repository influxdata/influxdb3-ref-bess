# CLI Examples

Curated `influxdb3` CLI commands for the BESS demo. Run any example with:

    make cli-example name=<example-name>

Or drop into an interactive shell:

    make cli

Or use the one-shot query Makefile target:

    make query sql='SELECT COUNT(*) FROM cell_readings'

Every example below can be copied into that shell as-is. Inside the `make cli` shell,
`$TOKEN` is pre-exported and `iql 'SQL'` is a shortcut for the full command.

## list-databases
List all databases on this server.

```bash
influxdb3 query --database bess --token $TOKEN "SHOW DATABASES"
```

## list-tables
List tables in the BESS database.

```bash
influxdb3 query --database bess --token $TOKEN "SHOW TABLES"
```

## cell-count
How many cell readings have we ingested?

```bash
influxdb3 query --database bess --token $TOKEN "SELECT COUNT(*) AS n FROM cell_readings"
```

## pack-soc
Current SoC for every pack.

```bash
influxdb3 query --database bess --token $TOKEN "SELECT pack_id, soc FROM pack_readings WHERE time >= NOW() - INTERVAL '1 minute' ORDER BY pack_id"
```

## min-cell-voltage-5m
Minimum cell voltage per pack over the last 5 minutes — the single most
important BESS query (cells drifting low preview BMS cutoffs).

```bash
influxdb3 query --database bess --token $TOKEN "SELECT pack_id, MIN(voltage) AS min_v FROM cell_readings WHERE time >= NOW() - INTERVAL '5 minutes' GROUP BY pack_id ORDER BY min_v"
```

## max-cell-temp-5m
Max cell temperature per pack over the last 5 minutes.

```bash
influxdb3 query --database bess --token $TOKEN "SELECT pack_id, MAX(temperature_c) AS max_t FROM cell_readings WHERE time >= NOW() - INTERVAL '5 minutes' GROUP BY pack_id ORDER BY max_t DESC"
```

## recent-alerts
Most recent alerts emitted by Processing Engine plugins.

```bash
influxdb3 query --database bess --token $TOKEN "SELECT time, reason, severity, pack_id, value FROM alerts ORDER BY time DESC LIMIT 10"
```

## list-triggers
Show the Processing Engine triggers registered.

```bash
influxdb3 query --database bess --token $TOKEN "SELECT * FROM system.processing_engine_triggers"
```

## pack-health-api
Call the Request-trigger HTTP endpoint directly (bypassing the UI proxy).

```bash
curl -s -H "Authorization: Bearer $TOKEN" "http://127.0.0.1:8181/api/v3/engine/pack_health?pack_id=pack-0"
```

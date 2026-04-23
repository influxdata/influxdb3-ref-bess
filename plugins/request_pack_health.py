"""Request trigger: GET /api/v3/engine/pack_health?pack_id=<id> returns pack status.

Binding: request path="pack_health", args={}
Returns: JSON { pack_id, latest: {current_a, soc, soh, time}, latest_alert: {...} | null }

Security note: pack_id is interpolated into SQL. The UI validates pack_id
against a strict regex before proxying. Direct callers of this endpoint
should apply the same regex inside the plugin — left for ARCHITECTURE.md.
"""

from __future__ import annotations


def process_request(influxdb3_local, query_parameters, request_headers, request_body, args=None):
    pack_id = query_parameters.get("pack_id")
    if not pack_id:
        return {"status": 400, "body": {"error": "missing required query param: pack_id"}}

    latest_rows = influxdb3_local.query(
        f"SELECT time, current_a, soc, soh FROM pack_readings "
        f"WHERE pack_id = '{pack_id}' ORDER BY time DESC LIMIT 1"
    )
    alert_rows = influxdb3_local.query(
        f"SELECT time, reason, severity, source, value FROM alerts "
        f"WHERE pack_id = '{pack_id}' ORDER BY time DESC LIMIT 1"
    )

    latest = latest_rows[0] if latest_rows else None
    latest_alert = alert_rows[0] if alert_rows else None

    return {
        "status": 200,
        "body": {
            "pack_id": pack_id,
            "latest": latest,
            "latest_alert": latest_alert,
        },
    }

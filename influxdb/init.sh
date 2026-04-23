#!/usr/bin/env bash
# Runs inside the influxdb3 container on startup. Idempotent: safe to re-run.
# Creates the BESS database, an operator token, last/distinct caches, and (in a
# later task) the Processing Engine triggers.
#
# Invoked from docker-compose as an `entrypoint` extension that waits for the
# server to accept admin calls, then runs this script, then execs the server.

set -euo pipefail

INFLUX_HOST="${INFLUX_HOST:-http://influxdb3:8181}"
RECOVERY_HOST="${RECOVERY_HOST:-http://influxdb3:8182}"
INFLUX_DB="${INFLUX_DB:-bess}"
TOKEN_FILE="/var/lib/influxdb3/.bess-operator-token"

log() { echo "[init] $*"; }

wait_for_api() {
    # /health requires auth and returns 401 for unauth'd probes. We only care
    # whether the server is responding to HTTP at all. `curl -s -o /dev/null`
    # exits 0 on any successful HTTP round-trip (including 401). Exit 7 means
    # connection refused — that's when we loop.
    local url="${INFLUX_HOST}/health"
    for _ in $(seq 1 120); do
        if curl -s --max-time 2 -o /dev/null "$url"; then return 0; fi
        sleep 1
    done
    echo "[init] FATAL: influxdb3 API did not become ready" >&2
    exit 1
}

# Reads the "token" field from a JSON file without requiring jq.
read_token_json() {
    python3 -c "import json,sys; print(json.load(open(sys.argv[1]))['token'])" "$1"
}

ensure_token() {
    if [[ -s "${TOKEN_FILE}" ]]; then
        log "operator token already present"
        return
    fi
    # Bootstrap: mint an admin token via the recovery endpoint. In this demo
    # we store it as the operator token; a production setup would mint a
    # scoped permission token from this admin and then discard the admin.
    # First attempt: create a fresh admin token (no prior token exists).
    # If that fails (token already exists on server), regenerate instead.
    log "minting admin/operator token via recovery endpoint"
    if ! influxdb3 create token \
            --admin \
            --host "${RECOVERY_HOST}" \
            --output-file "${TOKEN_FILE}" 2>&1 | tee /tmp/token-stdout; then
        log "create failed; trying regenerate"
        echo yes | influxdb3 create token \
            --admin --regenerate \
            --host "${RECOVERY_HOST}" \
            --output-file "${TOKEN_FILE}"
    fi
    chmod 600 "${TOKEN_FILE}"
}

cli() {
    # Invoke the CLI with host + admin token from the token file.
    local token
    token=$(read_token_json "${TOKEN_FILE}")
    influxdb3 --host "${INFLUX_HOST}" --token "${token}" "$@"
}

ensure_database() {
    if cli show databases 2>/dev/null | grep -q "^${INFLUX_DB}\$"; then
        log "database ${INFLUX_DB} already exists"
    else
        log "creating database ${INFLUX_DB}"
        cli create database "${INFLUX_DB}"
    fi
}

ensure_caches() {
    cli create last_cache cell_last \
        --database "${INFLUX_DB}" --table cell_readings \
        2>/dev/null || log "last_cache cell_last likely exists"
    cli create distinct_cache cell_id_distinct \
        --database "${INFLUX_DB}" --table cell_readings --column cell_id \
        2>/dev/null || log "distinct_cache cell_id_distinct likely exists"
}

ensure_triggers() {
    # Populated by Task 16. Left intentionally empty for Task 6.
    return 0
}

main() {
    wait_for_api
    ensure_token
    ensure_database
    ensure_caches
    ensure_triggers
    log "initialization complete"
}

main "$@"

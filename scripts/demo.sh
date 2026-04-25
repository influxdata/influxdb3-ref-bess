#!/usr/bin/env bash
# One-shot end-to-end demo of the BESS reference architecture.
# Brings the stack up, opens a browser, fires scenarios, shows results.
#
# Usage:
#   ./scripts/demo.sh             # reuse existing license volume if present
#   ./scripts/demo.sh --fresh     # wipe first; forces re-validation email click
#   ./scripts/demo.sh --no-browser
#   ./scripts/demo.sh --no-pause  # skip the intro keypress (CI / scripted runs)
#   ./scripts/demo.sh --help

set -euo pipefail

cd "$(dirname "$0")/.."

# ── args ──────────────────────────────────────────────────────────────────
FRESH=0
OPEN_BROWSER=1
PAUSE=1
# auto-skip the pause if not on a TTY (e.g. piped/captured runs)
[[ -t 0 ]] || PAUSE=0
for arg in "$@"; do
    case "$arg" in
        --fresh) FRESH=1 ;;
        --no-browser) OPEN_BROWSER=0 ;;
        --no-pause) PAUSE=0 ;;
        -h|--help)
            sed -n '2,11p' "$0" | sed 's/^# //; s/^#//'
            exit 0
            ;;
        *) echo "unknown arg: $arg" >&2; exit 2 ;;
    esac
done

# ── colors ────────────────────────────────────────────────────────────────
if [[ -t 1 ]]; then
    BOLD=$'\033[1m'; DIM=$'\033[2m'; RESET=$'\033[0m'
    FG_BLUE=$'\033[38;5;75m'; FG_GREEN=$'\033[38;5;42m'; FG_YELLOW=$'\033[38;5;221m'
    FG_RED=$'\033[38;5;203m'; FG_CYAN=$'\033[38;5;80m'; FG_MAGENTA=$'\033[38;5;177m'
    FG_GREY=$'\033[38;5;244m'   # borders, structure
    FG_TEXT=$'\033[38;5;252m'   # narrative/prose, lighter for readability
else
    BOLD= DIM= RESET= FG_BLUE= FG_GREEN= FG_YELLOW= FG_RED= FG_CYAN= FG_MAGENTA= FG_GREY= FG_TEXT=
fi

STEP=0
step() {
    STEP=$((STEP + 1))
    echo
    echo "${BOLD}${FG_BLUE}┌─ Step ${STEP}: $1${RESET}"
}
info()  { echo "${FG_GREY}│${RESET}  $*"; }
ok()    { echo "${FG_GREEN}│  ✓${RESET} $*"; }
warn()  { echo "${FG_YELLOW}│  ⚠${RESET}  $*"; }
fail()  { echo "${FG_RED}│  ✗${RESET}  $*"; }
note()  { echo "${FG_CYAN}│  ◆${RESET}  $*"; }
cmd()   { echo "${FG_MAGENTA}│  \$${RESET} ${DIM}$*${RESET}"; }
close_step() { echo "${FG_BLUE}└───────${RESET}"; }

banner() {
    # printf "%-64s" pads by BYTES, not characters — so any multi-byte glyph
    # in the title (em-dash, accented letters, …) shifts the right border
    # left by the byte-vs-char delta. Count chars with `wc -m` instead.
    local title="$1"
    local cw
    cw=$(printf '%s' "$title" | wc -m | tr -d ' ')
    local pad=$((64 - cw))
    [[ $pad -lt 0 ]] && pad=0
    echo
    echo "${BOLD}${FG_CYAN}╔══════════════════════════════════════════════════════════════════╗${RESET}"
    printf "${BOLD}${FG_CYAN}║${RESET}  ${BOLD}%s${RESET}%*s${BOLD}${FG_CYAN}║${RESET}\n" "$title" "$pad" ""
    echo "${BOLD}${FG_CYAN}╚══════════════════════════════════════════════════════════════════╝${RESET}"
}

# ── spinner ───────────────────────────────────────────────────────────────
spin_until() {
    # spin_until "label" "check-cmd" timeout_s
    #
    # The check-cmd may include pipes (e.g. `docker logs … | grep -q …`).
    # `grep -q` exits as soon as it finds a match, which sends SIGPIPE to
    # the upstream command. Under `set -o pipefail` (set globally above)
    # the pipeline's exit code becomes 141 (SIGPIPE) — and the if below
    # treats that as "no match", so the spinner loops forever even though
    # the grep DID find what we were looking for. Run the check in a
    # subshell with pipefail disabled so SIGPIPE on the upstream command
    # doesn't fail the pipeline.
    local label="$1" check="$2" timeout="${3:-60}"
    local spin=("⠋" "⠙" "⠹" "⠸" "⠼" "⠴" "⠦" "⠧" "⠇" "⠏")
    local start; start=$(date +%s); local i=0
    while true; do
        if (set +o pipefail; eval "$check") >/dev/null 2>&1; then
            printf "\r${FG_GREY}│${RESET}  ${FG_GREEN}✓${RESET} %s %s\n" "$label" "${DIM}($(( $(date +%s) - start ))s)${RESET}"
            return 0
        fi
        local elapsed=$(( $(date +%s) - start ))
        if (( elapsed >= timeout )); then
            printf "\r${FG_GREY}│${RESET}  ${FG_RED}✗${RESET} %s ${FG_RED}(timeout after %ds)${RESET}\n" "$label" "$timeout"
            return 1
        fi
        printf "\r${FG_GREY}│${RESET}  ${FG_YELLOW}%s${RESET} %s ${DIM}(%ds)${RESET}" "${spin[i % 10]}" "$label" "$elapsed"
        i=$((i + 1))
        sleep 0.2
    done
}

# ── helpers ───────────────────────────────────────────────────────────────
open_browser() {
    local url="$1"
    if [[ $OPEN_BROWSER -eq 0 ]]; then return; fi
    if command -v open >/dev/null 2>&1; then open "$url"
    elif command -v xdg-open >/dev/null 2>&1; then xdg-open "$url"
    else info "open this URL manually: $url"; fi
}

token() {
    docker compose exec -T influxdb3 cat /var/lib/influxdb3/.bess-token-plain 2>/dev/null | tr -d '\r\n'
}

query() {
    # query "<sql>"
    local sql="$1"
    docker compose exec -T -e "SQL=$sql" influxdb3 bash -c \
        'TOKEN=$(cat /var/lib/influxdb3/.bess-token-plain); influxdb3 query --database bess --token "$TOKEN" "$SQL"' 2>&1 \
        | grep -v "deprecated" || true
}

# Hit /api/v3/query_sql directly via curl so we can capture honest end-to-end
# wall-clock latency (curl's %{time_total}). Pretty-print JSON rows as a
# table, then print "responded in X.XXX ms" at the bottom. Same network path
# an external app would use — not the docker-exec path of `query`.
timed_query_table() {
    local sql="$1"
    local tok body_file
    tok=$(token)
    body_file=$(mktemp)
    local time_total
    time_total=$(curl -s -w '%{time_total}' \
        -o "$body_file" \
        -H "Authorization: Bearer ${tok}" \
        -H "Content-Type: application/json" \
        -X POST "http://localhost:8181/api/v3/query_sql" \
        -d "$(python3 -c 'import json,sys; print(json.dumps({"db":"bess","q":sys.argv[1],"format":"json"}))' "$sql")")
    local ms
    ms=$(awk -v t="$time_total" 'BEGIN{printf "%.3f", t*1000}')
    python3 - "$body_file" <<'PY'
import json, sys
rows = json.load(open(sys.argv[1]))
if not rows:
    print("(0 rows)")
    raise SystemExit
cols = list(rows[0].keys())
def cell(v):
    return "" if v is None else str(v)
widths = [max(len(c), max(len(cell(r.get(c))) for r in rows)) for c in cols]
sep = "+".join("-" * (w + 2) for w in widths)
print("+" + sep + "+")
print("|" + "|".join(f" {c:<{w}} " for c, w in zip(cols, widths)) + "|")
print("+" + sep + "+")
for r in rows:
    print("|" + "|".join(f" {cell(r.get(c)):<{w}} " for c, w in zip(cols, widths)) + "|")
print("+" + sep + "+")
PY
    rm -f "$body_file"
    printf "${FG_TEXT}responded in ${BOLD}${FG_GREEN}%s ms${RESET}${FG_TEXT} via /api/v3/query_sql${RESET}\n" "$ms"
}

# Curl an arbitrary endpoint, time it, pretty-print JSON, report latency.
# Use this for the Request-trigger demo so we get true end-to-end timing.
timed_get_json() {
    local url="$1"
    local tok body_file
    tok=$(token)
    body_file=$(mktemp)
    local time_total
    time_total=$(curl -s -w '%{time_total}' \
        -o "$body_file" \
        -H "Authorization: Bearer ${tok}" \
        "$url")
    local ms
    ms=$(awk -v t="$time_total" 'BEGIN{printf "%.3f", t*1000}')
    python3 -m json.tool < "$body_file" 2>/dev/null || cat "$body_file"
    rm -f "$body_file"
    printf "${FG_TEXT}responded in ${BOLD}${FG_GREEN}%s ms${RESET}\n" "$ms"
}

# ══════════════════════════════════════════════════════════════════════════
banner "BESS Reference Architecture — One-Shot Demo"
echo "${DIM}   InfluxDB 3 Enterprise · Python · FastAPI + HTMX · docker-compose${RESET}"
echo

# ── intro / talk-track ────────────────────────────────────────────────────
echo "${BOLD}What this demo shows${RESET}"
echo
echo "  ${FG_TEXT}A complete reference architecture for using InfluxDB 3 Enterprise to"
echo "  monitor a Battery Energy Storage System: 4 packs x 192 cells = 768 cells,"
echo "  ~2,000 telemetry points/sec, with anomaly detection and an HTTP API"
echo "  served by Python plugins running INSIDE the database.${RESET}"
echo
echo "${BOLD}${FG_YELLOW}>>${RESET}  ${BOLD}Headline Enterprise features on the stage${RESET}  ${BOLD}${FG_YELLOW}<<${RESET}"
echo
echo "    ${BOLD}${FG_YELLOW}◆${RESET}  ${BOLD}Processing Engine${RESET}"
echo "       ${FG_TEXT}Python plugins running inside the database. Three trigger types"
echo "       on display: WAL (fires on writes), Schedule (cron), Request (HTTP).${RESET}"
echo
echo "    ${BOLD}${FG_YELLOW}◆${RESET}  ${BOLD}Last Value Cache  +  Distinct Value Cache${RESET}"
echo "       ${FG_TEXT}In-memory caches read via table-valued SQL functions —"
echo "       cost stays flat as the underlying table grows.${RESET}"
echo
echo "    ${BOLD}${FG_YELLOW}◆${RESET}  ${BOLD}Standards-compliant SQL query engine${RESET}"
echo "       ${FG_TEXT}DataFusion-powered SQL — joins, window functions, CTEs,"
echo "       table-valued functions, INTERVAL arithmetic, date_bin().${RESET}"
echo
echo "${BOLD}Who's doing what${RESET}"
echo
echo "  ${FG_GREEN}[script]${RESET}    ${FG_TEXT}this terminal — orchestrates docker compose, runs CLI/curl${RESET}"
echo "  ${FG_BLUE}[ui]${RESET}        ${FG_TEXT}browser at localhost:8080 — HTMX polls FastAPI in bess-ui${RESET}"
echo "  ${FG_MAGENTA}[sim]${RESET}       ${FG_TEXT}bess-simulator container — writes line protocol continuously${RESET}"
echo "  ${FG_YELLOW}[db]${RESET}        ${FG_TEXT}bess-influxdb3 container — DB + Python plugins (Processing Engine)${RESET}"
echo
echo "${BOLD}What's about to happen${RESET}"
echo
echo "  ${FG_CYAN}1.${RESET} ${FG_GREEN}[script]${RESET} ${BOLD}Bring up the 6-service stack:${RESET}"
echo "       ${FG_TEXT}token-bootstrap -> influxdb3 -> init (db/caches/triggers) ->"
echo "       simulator -> ui -> scenarios (on-demand). Demo script issues"
echo "       'docker compose up -d' and waits for each service to be ready.${RESET}"
echo
echo "  ${FG_CYAN}2.${RESET} ${FG_GREEN}[script]${RESET} -> ${FG_BLUE}[ui]${RESET} ${BOLD}Open the control-room UI${RESET} in your browser."
echo "       ${FG_TEXT}Once open, the ${BOLD}browser polls FastAPI in bess-ui${RESET}${FG_TEXT} every 1-5s,"
echo "       which queries InfluxDB and renders the dashboard. This polling"
echo "       continues throughout the rest of the demo, independent of the"
echo "       script — that's why anything the script does shows up in the UI.${RESET}"
echo
echo "  ${FG_CYAN}3.${RESET} ${FG_GREEN}[script]${RESET} -> ${FG_MAGENTA}[sim]${RESET} -> ${FG_YELLOW}[db]${RESET} ${BOLD}Inject a thermal-runaway scenario${RESET}"
echo "       ${FG_TEXT}Script runs a one-shot scenario container (same image as the"
echo "       simulator, different entrypoint) that writes 80 deg C cell readings"
echo "       to InfluxDB. The DB's WAL trigger — wal_thermal_runaway.py running"
echo "       INSIDE the influxdb3 process — sees each write batch and writes${RESET}"
echo "       ${FG_TEXT}alert rows. The UI shows the new alerts on its next poll.${RESET}"
echo
echo "  ${FG_CYAN}4.${RESET} ${FG_GREEN}[script]${RESET} -> ${FG_YELLOW}[db]${RESET} ${BOLD}Query the alerts table${RESET} (script-side, via 'influxdb3 query')."
echo "       ${FG_TEXT}Pulls the 5 most recent alert rows. These rows did NOT come from"
echo "       the simulator — the WAL plugin wrote them. Proof the plugin ran.${RESET}"
echo
echo "  ${FG_CYAN}5.${RESET} ${FG_GREEN}[script]${RESET} -> ${FG_YELLOW}[db]${RESET} ${BOLD}Call a Processing Engine HTTP endpoint${RESET} (curl from script)."
echo "       ${FG_TEXT}'GET /api/v3/engine/pack_health' is served by request_pack_health.py"
echo "       running inside influxdb3 — Python in the database, no app server."
echo "       Same endpoint the UI's diagnostics panel calls.${RESET}"
echo
echo "  ${FG_CYAN}6.${RESET} ${FG_GREEN}[script]${RESET} -> ${FG_YELLOW}[db]${RESET} ${BOLD}Read the Last Value Cache${RESET} (script SQL)."
echo "       ${FG_TEXT}'SELECT COUNT(*) FROM last_cache(...)' returns instantly from memory.${RESET}"
echo "       ${FG_TEXT}A full 768-row scan runs in ~5-20 ms (the cost is materializing rows,${RESET}"
echo "       ${FG_TEXT}not finding them) — same cache the UI heatmap reads every 5s.${RESET}"
echo
if [[ $PAUSE -eq 1 ]]; then
    echo "${BOLD}${FG_YELLOW}Press [Enter] to begin${RESET}  ${FG_TEXT}(Ctrl-C to abort)${RESET}"
    read -r _
else
    echo "${FG_TEXT}--no-pause set; starting immediately.${RESET}"
fi
echo

# ── prereqs ───────────────────────────────────────────────────────────────
step "Prereqs"
if ! command -v docker >/dev/null; then fail "docker not on PATH"; exit 1; fi
if ! docker info >/dev/null 2>&1; then fail "docker daemon not running"; exit 1; fi
ok "Docker is running"
close_step

# ── fresh wipe (optional) ─────────────────────────────────────────────────
if [[ $FRESH -eq 1 ]]; then
    step "Wiping previous state (--fresh)"
    info "dropping .env and all volumes — you'll need to click a new validation email"
    cmd "make clean && rm -f .env"
    make clean >/dev/null 2>&1 || true
    rm -f .env
    ok "Clean slate"
    close_step
fi

# ── email / .env ──────────────────────────────────────────────────────────
step "Enterprise trial license — email"
if [[ -f .env ]] && grep -q '^INFLUXDB3_ENTERPRISE_EMAIL=.\+' .env; then
    EMAIL=$(grep '^INFLUXDB3_ENTERPRISE_EMAIL=' .env | cut -d= -f2-)
    ok "Reusing .env: trial registered to ${BOLD}$EMAIL${RESET}"
    NEEDS_VALIDATION=0
    if ! docker volume inspect influxdb3-ref-bess_influxdb-data >/dev/null 2>&1; then
        warn "No license-validated volume found — a new validation email will be sent"
        NEEDS_VALIDATION=1
    else
        info "License-validated volume present — no email click needed this run"
    fi
else
    info "${BOLD}InfluxDB 3 Enterprise requires a trial license tied to an email address.${RESET}"
    info "A validation link will be sent to the address you provide. You'll need to"
    info "click it on first run (~1 minute). The resulting license is cached in a Docker"
    info "volume; future runs skip this step unless you --fresh."
    echo "${FG_GREY}│${RESET}"
    printf "${FG_GREY}│${RESET}  ${BOLD}${FG_YELLOW}Enter email for the Enterprise trial license: ${RESET}"
    read -r EMAIL
    if [[ -z "$EMAIL" ]]; then fail "empty email, aborting"; exit 1; fi
    if [[ "$EMAIL" != *@* ]]; then fail "that doesn't look like an email address"; exit 1; fi
    [[ -f .env ]] || cp .env.example .env
    if grep -q '^INFLUXDB3_ENTERPRISE_EMAIL=' .env; then
        python3 - "$EMAIL" <<'PY'
import pathlib, re, sys
email = sys.argv[1]
p = pathlib.Path(".env")
p.write_text(re.sub(r'^INFLUXDB3_ENTERPRISE_EMAIL=.*$',
                    f'INFLUXDB3_ENTERPRISE_EMAIL={email}',
                    p.read_text(), flags=re.M))
PY
    else
        echo "INFLUXDB3_ENTERPRISE_EMAIL=${EMAIL}" >> .env
    fi
    ok "Registered ${BOLD}$EMAIL${RESET} — written to .env"
    NEEDS_VALIDATION=1
fi
close_step

# ── bring up ──────────────────────────────────────────────────────────────
step "Bringing up the stack"
cmd "docker compose up -d"
docker compose up -d 2>&1 | sed "s|^|${FG_GREY}│${RESET}  ${DIM}|" | sed "s|$|${RESET}|"
ok "Compose up issued"
close_step

# ── license validation (if fresh) ─────────────────────────────────────────
if [[ $NEEDS_VALIDATION -eq 1 ]]; then
    step "License validation — action required"
    echo "${FG_GREY}│${RESET}"
    echo "${FG_GREY}│${RESET}  ${BOLD}${FG_YELLOW}┌──────────────────────────────────────────────────────────┐${RESET}"
    echo "${FG_GREY}│${RESET}  ${BOLD}${FG_YELLOW}│${RESET}  ${BOLD}CHECK YOUR EMAIL: ${EMAIL}${RESET}"
    echo "${FG_GREY}│${RESET}  ${BOLD}${FG_YELLOW}│${RESET}  ${BOLD}Click the validation link.${RESET}"
    echo "${FG_GREY}│${RESET}  ${BOLD}${FG_YELLOW}│${RESET}  The demo continues automatically once the license"
    echo "${FG_GREY}│${RESET}  ${BOLD}${FG_YELLOW}│${RESET}  is verified (up to 10 minutes)."
    echo "${FG_GREY}│${RESET}  ${BOLD}${FG_YELLOW}└──────────────────────────────────────────────────────────┘${RESET}"
    echo "${FG_GREY}│${RESET}"
    # `docker compose logs` writes to STDERR for non-TTY containers — `2>&1`
    # is required or the grep sees nothing. Read the FULL log here (not
    # --tail N): once the server is licensed it stays licensed, but the
    # success message gets buried under hundreds of /health 401 lines as
    # time passes, so a small tail can scroll past the line we're looking
    # for. This step only runs on first boot anyway.
    if ! spin_until "Waiting for license verification" \
        "docker logs bess-influxdb3 2>&1 | grep -q 'Trial Enterprise license verified\\|valid license found'" 600; then
        fail "License verification timed out after 10 minutes."
        fail "Check your inbox (including spam) and re-run: ./scripts/demo.sh"
        exit 1
    fi
    ok "License verified — continuing"
    close_step
fi

# ── wait for init to finish ───────────────────────────────────────────────
step "Stack initialization"
spin_until "influxdb3 accepting HTTP (any response)" \
    "curl -s --max-time 2 -o /dev/null http://localhost:8181/health" 90 \
    || { fail "influxdb3 HTTP not responding"; docker logs --tail 30 bess-influxdb3 2>&1; exit 1; }
# NOTE: docker logs writes to stderr for non-TTY containers. Use 2>&1 (not
# 2>/dev/null) or the downstream grep sees nothing and waits forever.
spin_until "influxdb3-init complete (DB, caches, triggers)" \
    "docker logs --tail 50 bess-influxdb3-init 2>&1 | grep -q 'initialization complete'" 60 \
    || { fail "init did not complete"; docker logs bess-influxdb3-init 2>&1; exit 1; }
spin_until "simulator writing line protocol" \
    "docker logs --tail 20 bess-simulator 2>&1 | grep -qE 'simulator starting|wrote [0-9]+ lines'" 60 \
    || { fail "simulator not writing"; docker logs --tail 30 bess-simulator 2>&1; exit 1; }
spin_until "UI serving on :8080" \
    "curl -s -o /dev/null -w '%{http_code}' http://localhost:8080/ | grep -q 200" 30 \
    || { fail "UI not responding"; exit 1; }
close_step

# ── open browser ──────────────────────────────────────────────────────────
step "Opening UI"
info "UI at: ${BOLD}${FG_CYAN}http://localhost:8080${RESET}"
open_browser "http://localhost:8080"
ok "Browser opened (or URL printed above)"
info "Give the dashboard 5-10 seconds to populate KPIs, charts, and the heatmap."
close_step

# ── scenario: thermal runaway ─────────────────────────────────────────────
step "Firing scenario: thermal_runaway"
note "Ramps cell pack-0/mod-3/cell-5 to 80°C, holds briefly."
note "The WAL trigger (wal_thermal_runaway.py) fires on every write batch."
note "Watch the UI — 'Recent alerts' fills and the heatmap cell turns red."
info "Running the scenario (~25s). You can watch the UI while it runs."
cmd "SCENARIO_HOLD_S=15 make scenario name=thermal_runaway"
echo "${FG_GREY}│${RESET}"
docker compose --profile scenarios run --rm \
    -e SCENARIO=thermal_runaway -e SCENARIO_HOLD_S=15 scenarios 2>&1 \
    | grep --line-buffered -E "ramp|hold|complete|starting" \
    | sed -u "s|^|${FG_GREY}│${RESET}  ${DIM}|; s|\$|${RESET}|" \
    || true
ok "Scenario complete"
info "Giving the Processing Engine a moment to flush alert rows..."
sleep 3
close_step

# ── show alerts ───────────────────────────────────────────────────────────
step "Alerts written by the WAL plugin"
note "These rows were written by the Python plugin, NOT by the simulator."
note "Latency below is the wall-clock /api/v3/query_sql round-trip from this host."
cmd "SELECT time, pack_id, severity, reason, value FROM alerts ORDER BY time DESC LIMIT 5"
echo "${FG_GREY}│${RESET}"
timed_query_table "SELECT time, pack_id, severity, reason, value FROM alerts ORDER BY time DESC LIMIT 5" \
    | sed "s|^|${FG_GREY}│${RESET}  |"
close_step

# ── request trigger ──────────────────────────────────────────────────────
step "Calling the Request trigger (HTTP API backed by a Python plugin)"
note "GET /api/v3/engine/pack_health?pack_id=pack-0"
note "The server runs request_pack_health.py inline and returns JSON."
cmd "curl -H 'Authorization: Bearer \$TOKEN' http://localhost:8181/api/v3/engine/pack_health?pack_id=pack-0"
echo "${FG_GREY}│${RESET}"
timed_get_json "http://localhost:8181/api/v3/engine/pack_health?pack_id=pack-0" \
    | sed "s|^|${FG_GREY}│${RESET}  |"
close_step

# ── LVC ──────────────────────────────────────────────────────────────────
step "Last Value Cache — in-memory, ~5-20 ms for the full 768-row scan"
note "Read via the table-valued function last_cache('cell_readings','cell_last')."
cmd "SELECT COUNT(*) FROM last_cache('cell_readings', 'cell_last')"
echo "${FG_GREY}│${RESET}"
timed_query_table "SELECT COUNT(*) AS cells_in_cache FROM last_cache('cell_readings', 'cell_last')" \
    | sed "s|^|${FG_GREY}│${RESET}  |"
close_step

# ── summary ───────────────────────────────────────────────────────────────
echo
echo "${BOLD}${FG_GREEN}╔══════════════════════════════════════════════════════════════════╗${RESET}"
echo "${BOLD}${FG_GREEN}║${RESET}  ${BOLD}Demo complete.${RESET}                                                  ${BOLD}${FG_GREEN}║${RESET}"
echo "${BOLD}${FG_GREEN}╚══════════════════════════════════════════════════════════════════╝${RESET}"
echo
echo "  Next things to try:"
echo "    ${FG_MAGENTA}make scenario name=cell_drift${RESET}        # a slow-drift anomaly scenario"
echo "    ${FG_MAGENTA}make cli${RESET}                              # shell into the DB with TOKEN + iql helper"
echo "    ${FG_MAGENTA}make cli-example name=lvc-latest${RESET}      # curated examples in CLI_EXAMPLES.md"
echo "    ${FG_MAGENTA}./.venv/bin/pytest tests/test_scenarios -m scenario${RESET}  # re-run scenario tests"
echo
echo "  ${FG_GREY}UI: ${FG_CYAN}http://localhost:8080${RESET}    ${FG_GREY}API: ${FG_CYAN}http://localhost:8181${RESET}"
echo "  ${FG_GREY}Stop with:${RESET}  ${FG_MAGENTA}make down${RESET}  (preserves data)  ${FG_GREY}or${RESET}  ${FG_MAGENTA}make clean${RESET}  (wipes everything)"
echo

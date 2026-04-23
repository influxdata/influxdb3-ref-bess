"""Shared fixtures for scenario integration tests.

Scenario tests run against the already-running docker-compose stack
(`make up` first). They verify the Processing Engine plumbing end-to-end:
a scenario writes data, a plugin fires, an observable side effect happens
in InfluxDB.

If the compose stack isn't up, tests marked `scenario` are skipped.
"""

from __future__ import annotations

import shutil
import subprocess
import time
from typing import Any

import httpx
import pytest

INFLUX_URL = "http://localhost:8181"
INFLUX_DB = "bess"


def _docker_available() -> bool:
    return shutil.which("docker") is not None


def _compose_running() -> bool:
    if not _docker_available():
        return False
    try:
        # Find the running influxdb3 service container.
        result = subprocess.run(
            ["docker", "compose", "ps", "--services", "--filter", "status=running"],
            capture_output=True, text=True, timeout=5, cwd=_repo_root(),
        )
        return "influxdb3" in result.stdout.split()
    except (subprocess.TimeoutExpired, subprocess.CalledProcessError):
        return False


def _repo_root() -> str:
    from pathlib import Path
    return str(Path(__file__).resolve().parents[1])


def _read_token() -> str:
    """Read the operator token from inside the running influxdb3 container."""
    result = subprocess.run(
        ["docker", "compose", "exec", "-T", "influxdb3",
         "cat", "/var/lib/influxdb3/.bess-token-plain"],
        capture_output=True, text=True, check=True, cwd=_repo_root(),
    )
    return result.stdout.strip()


def _wait_for_healthy(url: str, token: str, timeout_s: int = 30) -> None:
    """Confirm the server responds to an authenticated query."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            r = httpx.post(
                f"{url}/api/v3/query_sql",
                headers={"Authorization": f"Bearer {token}",
                         "Content-Type": "application/json"},
                json={"db": INFLUX_DB, "q": "SELECT 1", "format": "json"},
                timeout=2.0,
            )
            if r.status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(1)
    raise RuntimeError(f"server at {url} did not become query-ready")


@pytest.fixture(scope="session")
def running_stack() -> tuple[str, str, str]:
    """Yield (url, token, database) for the running compose stack.

    Skips if the stack isn't up. Run `make up` first.
    """
    if not _compose_running():
        pytest.skip("docker compose stack is not running — run `make up` first")
    token = _read_token()
    _wait_for_healthy(INFLUX_URL, token)
    return INFLUX_URL, token, INFLUX_DB


def query_sql(url: str, token: str, db: str, sql: str) -> list[dict[str, Any]]:
    """Run a SQL query against the running server and return the parsed rows."""
    r = httpx.post(
        f"{url}/api/v3/query_sql",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        json={"db": db, "q": sql, "format": "json"},
        timeout=10.0,
    )
    r.raise_for_status()
    return r.json()


def count_rows(url: str, token: str, db: str, where: str) -> int:
    """Return COUNT(*) FROM <where>, or 0 if the table doesn't exist."""
    try:
        rows = query_sql(url, token, db, f"SELECT COUNT(*) AS n {where}")
        return int(rows[0]["n"]) if rows else 0
    except httpx.HTTPStatusError as e:
        # Table may not exist yet (e.g. no alerts yet).
        if e.response.status_code == 400 and b"not found" in e.response.content:
            return 0
        raise

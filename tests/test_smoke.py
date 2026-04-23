"""End-to-end smoke test: bring the compose stack up, verify data + UI.

Assumes INFLUXDB3_ENTERPRISE_EMAIL is set in .env and that a pre-validated
license volume is being restored (see FOR_MAINTAINERS.md).
"""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

import httpx
import pytest

REPO = Path(__file__).resolve().parents[1]


@pytest.mark.smoke
def test_compose_up_shows_data_and_ui():
    if not os.environ.get("RUN_SMOKE_DESTRUCTIVE"):
        pytest.skip("smoke test is destructive — set RUN_SMOKE_DESTRUCTIVE=1 to run")

    subprocess.run(["docker", "compose", "down", "-v"], cwd=REPO, check=False)
    subprocess.run(["docker", "compose", "up", "-d", "--build"], cwd=REPO, check=True)
    try:
        # Wait for UI to come up.
        for _ in range(180):
            try:
                r = httpx.get("http://localhost:8080/", timeout=2.0)
                if r.status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(1)
        else:
            subprocess.run(["docker", "compose", "logs"], cwd=REPO)
            pytest.fail("UI did not become ready")

        # Let the simulator write for 30 seconds.
        time.sleep(30)

        # KPI partial returns non-empty.
        r = httpx.get("http://localhost:8080/partials/kpi", timeout=5.0)
        assert r.status_code == 200
        assert b"Avg SoC" in r.content or b"kpi" in r.content

        # Chart partial returns a payload script.
        r = httpx.get("http://localhost:8080/partials/chart/voltage", timeout=5.0)
        assert r.status_code == 200
        assert b"data-chart-payload" in r.content
    finally:
        subprocess.run(["docker", "compose", "down", "-v"], cwd=REPO, check=False)

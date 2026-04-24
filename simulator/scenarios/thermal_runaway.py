"""Inject a cell thermal runaway event (rising temperature until alert threshold).

Targets pack-0/mod-3/cell-5. Writes directly as a one-shot — runs alongside the
main simulator loop. Takes ~30s.
"""

from __future__ import annotations

import logging
import os
import time

from simulator.signals import CellReading
from simulator.writer import InfluxDB3Writer

log = logging.getLogger("scenarios.thermal_runaway")


SITE = "S1"
PACK = "pack-0"
MODULE = "mod-3"
CELL = "cell-5"
START_TEMP_C = 28.0
RISE_RATE_C_PER_S = float(os.environ.get("SCENARIO_RISE_RATE_C_PER_S", "5.0"))
HOLD_TEMP_C = 80.0
HOLD_DURATION_S = int(os.environ.get("SCENARIO_HOLD_S", "15"))
TICK_INTERVAL_S = 1.0


def _writer_from_env() -> InfluxDB3Writer:
    from simulator.config import Config

    cfg = Config.from_env()
    return InfluxDB3Writer(url=cfg.influx_url, token=cfg.influx_token, database=cfg.influx_db)


def run(writer: InfluxDB3Writer | None = None) -> None:
    own = writer is None
    writer = writer or _writer_from_env()

    temperature = START_TEMP_C
    log.info("thermal runaway starting on %s/%s/%s/%s", SITE, PACK, MODULE, CELL)

    # Ramp
    while temperature < HOLD_TEMP_C:
        writer.write_record(
            CellReading(
                site=SITE,
                pack_id=PACK,
                module_id=MODULE,
                cell_id=CELL,
                voltage=3.8,
                temperature_c=temperature,
            )
        )
        writer.flush()
        log.info("  ramp: %.1f°C", temperature)
        temperature += RISE_RATE_C_PER_S * TICK_INTERVAL_S
        time.sleep(TICK_INTERVAL_S)

    # Hold
    for i in range(HOLD_DURATION_S):
        writer.write_record(
            CellReading(
                site=SITE,
                pack_id=PACK,
                module_id=MODULE,
                cell_id=CELL,
                voltage=3.7,
                temperature_c=HOLD_TEMP_C,
            )
        )
        writer.flush()
        if i % 10 == 0:
            log.info("  hold: %d/%d s at %.1f°C", i, HOLD_DURATION_S, HOLD_TEMP_C)
        time.sleep(TICK_INTERVAL_S)

    if own:
        writer.close()
    log.info("thermal runaway complete")


def main() -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

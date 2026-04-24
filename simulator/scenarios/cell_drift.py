"""Drift a cell's voltage downward until below nominal (slow anomaly)."""

from __future__ import annotations

import logging
import time

from simulator.signals import CellReading
from simulator.writer import InfluxDB3Writer

log = logging.getLogger("scenarios.cell_drift")

SITE = "S1"
PACK = "pack-1"
MODULE = "mod-0"
CELL = "cell-8"
START_V = 3.7
END_V = 3.0  # hard stop; we want the final write to be ~3.1 (below 3.2 nominal floor)
DROP_V_PER_S = 0.02
TICK_INTERVAL_S = 1.0


def _writer_from_env() -> InfluxDB3Writer:
    from simulator.config import Config

    cfg = Config.from_env()
    return InfluxDB3Writer(url=cfg.influx_url, token=cfg.influx_token, database=cfg.influx_db)


def run(writer: InfluxDB3Writer | None = None) -> None:
    own = writer is None
    writer = writer or _writer_from_env()
    v = START_V
    log.info("cell drift starting on %s/%s/%s/%s", SITE, PACK, MODULE, CELL)
    while v > END_V:
        writer.write_record(
            CellReading(
                site=SITE,
                pack_id=PACK,
                module_id=MODULE,
                cell_id=CELL,
                voltage=v,
                temperature_c=28.0,
            )
        )
        writer.flush()
        v -= DROP_V_PER_S * TICK_INTERVAL_S
        time.sleep(TICK_INTERVAL_S)
    if own:
        writer.close()
    log.info("cell drift complete")


def main() -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

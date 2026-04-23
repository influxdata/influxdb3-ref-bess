"""Simulator entrypoint: build a Site, tick at a real-time cadence, write to InfluxDB."""

from __future__ import annotations

import logging
import signal
import sys
import time

from simulator.config import Config
from simulator.signals import Site
from simulator.writer import InfluxDB3Writer

log = logging.getLogger("simulator")


def run(cfg: Config) -> None:
    seed = cfg.seed if cfg.seed is not None else int(time.time())
    site = Site(site="S1", n_packs=cfg.n_packs, seed=seed)
    writer = InfluxDB3Writer(url=cfg.influx_url, token=cfg.influx_token, database=cfg.influx_db)

    total_signals = cfg.n_packs * 16 * 12 + cfg.n_packs + 1
    # Each tick emits every signal once. To hit target rate_pps, tick every
    # (total_signals / rate_pps) seconds. Clamp minimum to 0.01s so a very
    # high rate doesn't spin the CPU. Clamp maximum to 60s so a very low
    # rate still feels like a live demo.
    tick_interval_s = max(0.01, min(60.0, total_signals / max(cfg.rate_pps, 1)))
    effective_pps = int(total_signals / tick_interval_s)
    log.info(
        "simulator starting: %d signals, target %d pps, effective %d pps, tick every %.3fs",
        total_signals,
        cfg.rate_pps,
        effective_pps,
        tick_interval_s,
    )

    running = True

    def _stop(*_: object) -> None:
        nonlocal running
        running = False

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    t = 0
    next_tick = time.monotonic()
    started = time.monotonic()
    while running:
        if cfg.duration_s is not None and (time.monotonic() - started) >= cfg.duration_s:
            break
        for rec in site.tick(t):
            writer.write_record(rec)
        t += max(1, int(tick_interval_s))
        next_tick += tick_interval_s
        sleep_for = next_tick - time.monotonic()
        if sleep_for > 0:
            time.sleep(sleep_for)

    writer.close()
    log.info("simulator stopped cleanly")


def main() -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    # httpx logs one INFO line per HTTP request — deafening on a tight loop.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    cfg = Config.from_env()
    run(cfg)
    return 0


if __name__ == "__main__":
    sys.exit(main())

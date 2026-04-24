"""Batched line-protocol writer wrapping the InfluxDB 3 HTTP API.

Kept small and dependency-light (stdlib + httpx) so the code is easy to read
and adapt. Batches on count OR time, whichever comes first, and dispatches
flushes to a small thread pool so multiple POSTs can be in flight at once.
"""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any

import httpx

from simulator.signals import CellReading, InverterReading, PackReading

log = logging.getLogger("simulator.writer")


def _escape_tag(v: str) -> str:
    return v.replace(",", r"\,").replace(" ", r"\ ").replace("=", r"\=")


def to_line(record: CellReading | PackReading | InverterReading, ts_ns: int) -> str:
    if isinstance(record, CellReading):
        tags = (
            f"site={_escape_tag(record.site)},"
            f"pack_id={_escape_tag(record.pack_id)},"
            f"module_id={_escape_tag(record.module_id)},"
            f"cell_id={_escape_tag(record.cell_id)}"
        )
        fields = f"voltage={record.voltage},temperature_c={record.temperature_c}"
        return f"cell_readings,{tags} {fields} {ts_ns}"
    if isinstance(record, PackReading):
        tags = f"site={_escape_tag(record.site)},pack_id={_escape_tag(record.pack_id)}"
        fields = f"current_a={record.current_a},soc={record.soc},soh={record.soh}"
        return f"pack_readings,{tags} {fields} {ts_ns}"
    if isinstance(record, InverterReading):
        tags = f"site={_escape_tag(record.site)}"
        fields = f"power_kw={record.power_kw}"
        return f"inverter_readings,{tags} {fields} {ts_ns}"
    raise TypeError(f"unknown record type: {type(record)!r}")


class InfluxDB3Writer:
    """Batched, parallel HTTP writer.

    Main thread (the simulator tick loop) calls `write_record`. Every
    `batch_size` lines (or `flush_interval_s` seconds, whichever first) the
    buffered batch is handed off to a worker thread that POSTs it. Up to
    `concurrency` requests can be in flight simultaneously. `close()` drains
    the pool cleanly.
    """

    def __init__(
        self,
        url: str,
        token: str,
        database: str,
        batch_size: int = 10000,
        flush_interval_s: float = 2.0,
        concurrency: int = 8,
    ) -> None:
        self._url = url.rstrip("/")
        self._params = {
            "db": database,
            "precision": "nanosecond",
            "accept_partial": "false",
        }
        self._headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "text/plain; charset=utf-8",
        }
        self._batch_size = batch_size
        self._flush_interval_s = flush_interval_s
        self._buf: list[str] = []
        self._last_flush = time.monotonic()
        # One HTTP client per worker so connection pools are fully used.
        self._clients_lock = threading.Lock()
        self._clients: list[httpx.Client] = [httpx.Client(timeout=15.0) for _ in range(concurrency)]
        self._pool = ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix="influx-writer")
        self._pending: list[Future[int]] = []
        # Stats (single-threaded access from the tick loop only).
        self._stats_lines = 0
        self._stats_flushes = 0
        self._stats_last_log = time.monotonic()

    def write_record(self, record: Any, ts_ns: int | None = None) -> None:
        if ts_ns is None:
            ts_ns = time.time_ns()
        self._buf.append(to_line(record, ts_ns))
        if (
            len(self._buf) >= self._batch_size
            or (time.monotonic() - self._last_flush) >= self._flush_interval_s
        ):
            self._dispatch_flush()

    def flush(self) -> None:
        """Flush the current buffer and wait for all in-flight writes."""
        self._dispatch_flush()
        self._drain(wait=True)

    # ── internals ────────────────────────────────────────────────────────

    def _dispatch_flush(self) -> None:
        if not self._buf:
            return
        body = "\n".join(self._buf).encode("utf-8")
        n = len(self._buf)
        self._buf = []
        self._last_flush = time.monotonic()
        fut = self._pool.submit(self._post, body, n)
        self._pending.append(fut)
        self._drain(wait=False)

    def _post(self, body: bytes, n: int) -> int:
        client = self._checkout_client()
        try:
            resp = client.post(
                f"{self._url}/api/v3/write_lp",
                params=self._params,
                headers=self._headers,
                content=body,
            )
            resp.raise_for_status()
            return n
        finally:
            self._return_client(client)

    def _checkout_client(self) -> httpx.Client:
        with self._clients_lock:
            return self._clients.pop()

    def _return_client(self, client: httpx.Client) -> None:
        with self._clients_lock:
            self._clients.append(client)

    def _drain(self, wait: bool) -> None:
        """Reap completed futures; raise on errors. If `wait`, block on all."""
        remaining: list[Future[int]] = []
        for fut in self._pending:
            if wait or fut.done():
                n = fut.result()  # raises if the worker threw
                self._stats_lines += n
                self._stats_flushes += 1
            else:
                remaining.append(fut)
        self._pending = remaining
        self._maybe_log_stats()

    def _maybe_log_stats(self) -> None:
        now = time.monotonic()
        elapsed = now - self._stats_last_log
        if elapsed < 10.0 or self._stats_flushes == 0:
            return
        log.info(
            "wrote %d lines in %d flushes over %.1fs (~%d lines/s, %d lines/flush, in-flight=%d)",
            self._stats_lines,
            self._stats_flushes,
            elapsed,
            int(self._stats_lines / elapsed),
            int(self._stats_lines / self._stats_flushes),
            len(self._pending),
        )
        self._stats_lines = 0
        self._stats_flushes = 0
        self._stats_last_log = now

    def close(self) -> None:
        self.flush()
        self._pool.shutdown(wait=True)
        for c in self._clients:
            c.close()

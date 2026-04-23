"""Batched line-protocol writer wrapping the InfluxDB 3 HTTP API.

Kept small and dependency-light (stdlib + httpx) so the code is easy to read
and adapt. Batches on count OR time, whichever comes first.
"""

from __future__ import annotations

import time
from typing import Any

import httpx

from simulator.signals import CellReading, InverterReading, PackReading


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
    def __init__(
        self,
        url: str,
        token: str,
        database: str,
        batch_size: int = 5000,
        flush_interval_s: float = 1.0,
    ) -> None:
        self._url = url.rstrip("/")
        self._headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "text/plain; charset=utf-8",
        }
        self._database = database
        self._batch_size = batch_size
        self._flush_interval_s = flush_interval_s
        self._buf: list[str] = []
        self._last_flush = time.monotonic()
        self._client = httpx.Client(timeout=10.0)

    def write_record(self, record: Any, ts_ns: int | None = None) -> None:
        if ts_ns is None:
            ts_ns = time.time_ns()
        self._buf.append(to_line(record, ts_ns))
        if (
            len(self._buf) >= self._batch_size
            or (time.monotonic() - self._last_flush) >= self._flush_interval_s
        ):
            self.flush()

    def flush(self) -> None:
        if not self._buf:
            return
        body = "\n".join(self._buf).encode("utf-8")
        self._buf.clear()
        self._last_flush = time.monotonic()
        resp = self._client.post(
            f"{self._url}/api/v3/write_lp",
            params={"db": self._database, "precision": "nanosecond", "accept_partial": "false"},
            headers=self._headers,
            content=body,
        )
        resp.raise_for_status()

    def close(self) -> None:
        self.flush()
        self._client.close()

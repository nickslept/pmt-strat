"""Raw JSONL writer for the live recorder.

Layout (UTC date / hour of ts_recv):
    <raw_dir>/<source>/YYYY-MM-DD/HH.jsonl   one line per message: ts_recv, source, channel, payload
    <raw_dir>/gaps.jsonl                     one line per gap: source, start_ts, end_ts, reason

Raw files are append-only and never edited. Lines are flushed by `flush()` (the recorder calls it every
second) and on every hour rotation, so a crash loses at most about a second of data.
"""

from __future__ import annotations

import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import IO

from pmedge.timeutil import NS


class Clock:
    """Our receive clock: UTC ns, strictly increasing within the process.

    Strictly increasing matters: BookReplay groups rows by (ts_recv, event), so two messages must never
    share a ts_recv (Windows clocks can be coarse).
    """

    def __init__(self) -> None:
        self._last = 0

    def now(self) -> int:
        t = time.time_ns()
        if t <= self._last:
            t = self._last + 1
        self._last = t
        return t


def hour_path(raw_dir: Path, source: str, ts_ns: int) -> Path:
    dt = datetime.fromtimestamp(ts_ns // NS, tz=UTC)
    return Path(raw_dir) / source / dt.strftime("%Y-%m-%d") / f"{dt.hour:02d}.jsonl"


class RawWriter:
    def __init__(self, raw_dir: Path):
        self.raw_dir = Path(raw_dir)
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        self._files: dict[str, tuple[Path, IO[str]]] = {}
        self.lines_written: dict[str, int] = {}
        self._last_fsync = time.monotonic()

    # ---- messages -------------------------------------------------------------------------------
    def write(self, source: str, channel: str, payload: str, ts_recv: int) -> None:
        path = hour_path(self.raw_dir, source, ts_recv)
        cur = self._files.get(source)
        if cur is None or cur[0] != path:
            if cur is not None:
                cur[1].flush()
                cur[1].close()
            path.parent.mkdir(parents=True, exist_ok=True)
            f = open(path, "a", encoding="utf-8", newline="\n")  # noqa: SIM115
            self._files[source] = (path, f)
            cur = self._files[source]
        line = json.dumps(
            {"ts_recv": ts_recv, "source": source, "channel": channel, "payload": payload},
            separators=(",", ":"),
        )
        cur[1].write(line + "\n")
        self.lines_written[source] = self.lines_written.get(source, 0) + 1

    def flush(self, fsync_every_s: float = 10.0) -> None:
        do_sync = time.monotonic() - self._last_fsync >= fsync_every_s
        for _, f in self._files.values():
            f.flush()
            if do_sync:
                try:
                    os.fsync(f.fileno())
                except OSError:
                    pass
        if do_sync:
            self._last_fsync = time.monotonic()

    def close(self) -> None:
        for _, f in self._files.values():
            try:
                f.flush()
                f.close()
            except OSError:
                pass
        self._files.clear()

    # ---- gaps -----------------------------------------------------------------------------------
    @property
    def gaps_path(self) -> Path:
        return self.raw_dir / "gaps.jsonl"

    def write_gap(self, source: str, start_ts: int, end_ts: int, reason: str) -> None:
        line = json.dumps(
            {"source": source, "start_ts": int(start_ts), "end_ts": int(end_ts), "reason": reason},
            separators=(",", ":"),
        )
        with open(self.gaps_path, "a", encoding="utf-8", newline="\n") as f:
            f.write(line + "\n")

    # ---- restart support ------------------------------------------------------------------------
    def last_ts(self, source: str) -> int | None:
        """ts_recv of the last line already on disk for a source (from an earlier run), or None."""
        return last_ts_on_disk(self.raw_dir, source)


def last_ts_on_disk(raw_dir: Path, source: str) -> int | None:
    src = Path(raw_dir) / source
    if not src.exists():
        return None
    files = sorted(src.glob("*/*.jsonl"))
    for path in reversed(files):
        try:
            with open(path, "rb") as f:
                f.seek(0, os.SEEK_END)
                size = f.tell()
                f.seek(max(0, size - 65536))
                tail = f.read().decode("utf-8", errors="replace")
        except OSError:
            continue
        for line in reversed(tail.splitlines()):
            try:
                return int(json.loads(line)["ts_recv"])
            except (ValueError, KeyError, TypeError):
                continue  # partial last line after a crash
    return None


def iter_raw_lines(path: Path):
    """Yield parsed raw lines; skips a truncated last line left by a crash."""
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue

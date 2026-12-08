"""Triple-barrier labels (W5).

For each grid time t in [session_start, last_entry] and each outcome (yes / no):
buy at the best ask of the book the backtester would fill on (BookReplay.at(t + latency)), then walk
the later book updates of that outcome up to the session's exit_time. Label 1 if the best bid reaches
the fee-aware target first, 0 if it touches the stop first or neither happens by the cutoff.
Exits are judged on the bid (a taker sells into the bid), entries on the ask.
"""

from __future__ import annotations

import functools
from datetime import date
from pathlib import Path

import polars as pl

from pmedge.fees import target_bid, to_tick
from pmedge.schemas import LABELS
from pmedge.store.book import BookReplay
from pmedge.store.io import read_days, table_path, write_day
from pmedge.timeutil import NS, minute_grid, prev_trading_day, session_from_cfg

OUTCOMES = ("yes", "no")
TAKE_PROFIT, STOP, CUTOFF = "take_profit", "stop", "cutoff"


def replay_days(day: date) -> list[date]:
    """Partitions loaded for a day: every date from the previous trading day through `day`.

    Books are trade-triggered and sparse, so the book in force at 09:30 is usually the last one of the
    previous session (or a weekend partition, if any). Only rows with ts_recv <= query time are used.
    """
    start = prev_trading_day(day)
    return [date.fromordinal(o) for o in range(start.toordinal(), day.toordinal() + 1)]


@functools.lru_cache(maxsize=64)
def _cached_replay(root: str, day: date, stamp: tuple) -> BookReplay:
    return BookReplay.from_days(Path(root), replay_days(day))


def load_replay(root: Path, day: date) -> BookReplay:
    """Cached per (root, day); the cache key includes the input files' mtimes, so rewritten data is reloaded."""
    stamp = tuple(
        p.stat().st_mtime_ns if (p := table_path(Path(root), "pm_book_events", d)).exists() else 0
        for d in replay_days(day)
    )
    return _cached_replay(str(root), day, stamp)


def _empty() -> pl.DataFrame:
    return pl.from_arrow(LABELS.empty_table())


def label_day(replay: BookReplay, cfg, day: date) -> pl.DataFrame:
    """Label rows for one trading day from an already built replay (no I/O)."""
    sess = session_from_cfg(day, cfg)
    tr = cfg.trading
    latency_ns = int(tr.latency_ms) * NS // 1000
    grid = minute_grid(sess.open_ns, sess.last_entry_ns, cfg.grid.snapshot_interval_s)

    rows: dict[str, list] = {f.name: [] for f in LABELS}
    for outcome in OUTCOMES:
        for t in grid:
            t_fill = t + latency_ns
            book = replay.at(t_fill, outcome)
            if book is None or book.best_ask is None:
                continue
            entry_px = float(book.best_ask)
            tgt = target_bid(entry_px, tr.profit_per_share, tr.fee_rate, cfg.market.tick_size)
            stop = to_tick(entry_px - tr.stop_distance, cfg.market.tick_size)

            label, exit_ts, reason = 0, sess.exit_ns, CUTOFF
            for upd in replay.iter_updates(outcome, after=t_fill, until=sess.exit_ns):
                bid = upd.best_bid
                if bid is None:
                    continue
                if bid <= stop + 1e-9:  # stop wins ties (only possible if target <= stop)
                    label, exit_ts, reason = 0, upd.ts_book, STOP
                    break
                if bid >= tgt - 1e-9:
                    label, exit_ts, reason = 1, upd.ts_book, TAKE_PROFIT
                    break

            rows["ts"].append(t)
            rows["outcome"].append(outcome)
            rows["entry_px"].append(entry_px)
            rows["entry_sz"].append(float(book.ask_size))
            rows["target_px"].append(float(tgt))
            rows["stop_px"].append(stop)
            rows["label"].append(label)
            rows["exit_ts"].append(exit_ts)
            rows["exit_reason"].append(reason)
            # age relative to the grid time t (the decision time), not t + latency
            rows["book_age_s"].append((t - book.ts_book) / NS)

    if not rows["ts"]:
        return _empty()
    df = pl.from_arrow(pl.DataFrame(rows).to_arrow().select(LABELS.names).cast(LABELS))
    return df.sort(["ts", "outcome"])


def build_labels(cfg, day: date, root: Path | None = None, write: bool = True) -> pl.DataFrame:
    """Build (and by default write) labels/<day>.parquet under `root` (defaults to cfg.data.root_path)."""
    root = Path(root) if root is not None else cfg.data.root_path
    df = label_day(load_replay(root, day), cfg, day)
    if write:
        write_day(root, "labels", day, df)
    return df


def read_labels(root: Path, days: list[date]) -> pl.DataFrame:
    return read_days(Path(root), "labels", days)


def label_summary(df: pl.DataFrame) -> pl.DataFrame:
    """Per outcome: rows, base rate (mean label) and the exit_reason mix as fractions."""
    if df.is_empty():
        return pl.DataFrame(
            schema={
                "outcome": pl.String,
                "n": pl.UInt32,
                "base_rate": pl.Float64,
                TAKE_PROFIT: pl.Float64,
                STOP: pl.Float64,
                CUTOFF: pl.Float64,
                "median_book_age_s": pl.Float64,
            }
        )
    return (
        df.group_by("outcome")
        .agg(
            pl.len().alias("n"),
            pl.col("label").cast(pl.Float64).mean().alias("base_rate"),
            *[(pl.col("exit_reason") == r).mean().alias(r) for r in (TAKE_PROFIT, STOP, CUTOFF)],
            pl.col("book_age_s").median().alias("median_book_age_s"),
        )
        .sort("outcome")
    )

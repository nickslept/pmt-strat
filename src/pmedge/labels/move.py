"""Midpoint-move labels for the regression model.

For each grid time t in [session_start, last_entry] (the same grid as the taker labels): the Yes midpoint at t
(book in force at t, ts_recv <= t) and at min(t + h, exit_time) for each horizon h. The label is the signed move
mid(t + h) - mid(t) in dollars per share. The No midpoint is 1 - Yes midpoint, so a down move is the No move.
Midpoints use 0 / 1 for a missing bid / ask, as in features/build.py. Horizons never run past exit_time, so
labels never cross into the next day.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import numpy as np
import polars as pl

from pmedge.labels.triple_barrier import load_replay
from pmedge.store.book import Book, BookReplay
from pmedge.store.io import write_day
from pmedge.timeutil import MIN_NS, minute_grid, session_from_cfg

HORIZONS = (15, 30, 60)  # minutes
TABLE = "move_labels"


def yes_mid(book: Book | None) -> float:
    if book is None:
        return float("nan")
    bid = book.best_bid if book.best_bid is not None else 0.0
    ask = book.best_ask if book.best_ask is not None else 1.0
    return (bid + ask) / 2


def move_label_day(replay: BookReplay, cfg, day: date, horizons=HORIZONS) -> pl.DataFrame:
    sess = session_from_cfg(day, cfg)
    grid = np.array(
        minute_grid(sess.open_ns, sess.last_entry_ns, cfg.grid.snapshot_interval_s), dtype=np.int64
    )
    mid0 = np.array([yes_mid(replay.at(int(t), "yes")) for t in grid])
    out = {"ts": grid, "mid": mid0}
    for h in horizons:
        t1 = np.minimum(grid + h * MIN_NS, sess.exit_ns)
        m1 = np.array([yes_mid(replay.at(int(t), "yes")) for t in t1])
        out[f"move_{h}m"] = m1 - mid0
    return pl.DataFrame(out).filter(pl.col("mid").is_not_nan())


def build_move_labels(cfg, day: date, book_root: Path, out_root: Path, horizons=HORIZONS) -> pl.DataFrame:
    """Labels from the books under `book_root`, written to `out_root`/parquet/move_labels/<day>.parquet."""
    df = move_label_day(load_replay(Path(book_root), day), cfg, day, horizons)
    write_day(Path(out_root), TABLE, day, df)
    return df

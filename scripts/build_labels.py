"""Build triple-barrier labels for every trading day in [start, end] that has pm_book_events.

Usage: uv run python scripts/build_labels.py --start 2026-09-22 --end 2026-12-04 [--config path] [--root path]
"""

from __future__ import annotations

import argparse
from pathlib import Path

import polars as pl

from pmedge.config import load_settings
from pmedge.labels.triple_barrier import build_labels, label_summary
from pmedge.store.io import available_days
from pmedge.timeutil import trading_days


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--start", help="first ET date (default data.history_start)")
    ap.add_argument("--end", help="last ET date (default data.history_end)")
    ap.add_argument("--config", default=None)
    ap.add_argument("--root", default=None, help="data root (default data.root from config)")
    args = ap.parse_args(argv)

    cfg = load_settings(args.config)
    root = Path(args.root) if args.root else cfg.data.root_path
    have = set(available_days(root, "pm_book_events"))
    days = [
        d
        for d in trading_days(args.start or cfg.data.history_start, args.end or cfg.data.history_end)
        if d in have
    ]
    if not days:
        print(f"no trading days with pm_book_events under {root}")
        return 1

    frames = []
    for d in days:
        df = build_labels(cfg, d, root)
        frames.append(df)
        print(f"{d}: {len(df)} rows, yes base {_rate(df, 'yes')}, no base {_rate(df, 'no')}")

    allf = pl.concat(frames)
    with pl.Config(tbl_cols=-1, tbl_width_chars=200):
        print(f"\nlabels for {len(days)} days ({days[0]} to {days[-1]}), {len(allf)} rows")
        print(label_summary(allf))
    return 0


def _rate(df: pl.DataFrame, outcome: str) -> str:
    sub = df.filter(pl.col("outcome") == outcome)
    return f"{sub['label'].cast(pl.Float64).mean():.3f}" if len(sub) else "n/a"


if __name__ == "__main__":
    raise SystemExit(main())

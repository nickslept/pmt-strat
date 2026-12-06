"""Run the backtest over a date range and save it under data/runs/<run_id>/.

uv run python scripts/run_backtest.py --start 2026-10-01 --end 2026-12-04 --predictions data/preds.parquet
uv run python scripts/run_backtest.py --start 2026-11-18 --end 2026-11-18 --dummy --fill-fraction 0.5
"""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
from pathlib import Path

import polars as pl

from pmedge.backtest.engine import dummy_predictions, run_backtest, save_run, summary
from pmedge.config import load_settings
from pmedge.timeutil import trading_days


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument(
        "--predictions", help="parquet file (or directory of files) with schemas.PREDICTIONS rows"
    )
    src.add_argument("--dummy", action="store_true", help="random dummy predictions (engine test)")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--fill-fraction", type=float)
    ap.add_argument("--max-book-age-s", type=float)
    ap.add_argument("--run-id")
    ap.add_argument("--config")
    ap.add_argument("--root", help="data root (default: cfg.data.root)")
    a = ap.parse_args(argv)

    cfg = load_settings(a.config)
    if a.fill_fraction is not None:
        cfg = cfg.with_overrides(**{"trading.fill_fraction": a.fill_fraction})
    root = Path(a.root) if a.root else cfg.data.root_path
    days = trading_days(a.start, a.end)
    if a.dummy:
        preds = dummy_predictions(cfg, root, days, a.seed)
    else:
        p = Path(a.predictions)
        preds = pl.read_parquet(p / "*.parquet" if p.is_dir() else p)
    res = run_backtest(cfg, preds, root, days, max_book_age_s=a.max_book_age_s)
    run_id = a.run_id or datetime.now(UTC).strftime("bt_%Y%m%dT%H%M%SZ")
    run_dir = save_run(res, cfg, cfg.data.root_path / "runs" / run_id)
    print(f"[{run_id}] {summary(res)} Saved to {run_dir}.")


if __name__ == "__main__":
    main()

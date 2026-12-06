"""Build maker labels (1-share bid each minute, queue-based fills) for every day with books and trades.

uv run python scripts/build_maker_labels.py [--config config/december.yaml] [--credits proportional none]
Writes tables maker_labels (proportional cancel credit) and maker_labels_none.
"""

from __future__ import annotations

import argparse

import polars as pl

from pmedge.config import load_settings
from pmedge.labels.maker import build_maker_labels, maker_summary
from pmedge.store.io import available_days
from pmedge.timeutil import is_trading_day


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config")
    ap.add_argument("--credits", nargs="*", default=["proportional", "none"])
    a = ap.parse_args()
    cfg = load_settings(a.config)
    root = cfg.data.root_path
    days = sorted(
        set(available_days(root, "pm_book_events"))
        & set(available_days(root, "pm_trades"))
    )
    days = [d for d in days if is_trading_day(d)]
    for credit in a.credits:
        df = pl.concat([build_maker_labels(cfg, d, root, credit) for d in days])
        print(credit, len(days), "days")
        print(maker_summary(df))


if __name__ == "__main__":
    main()

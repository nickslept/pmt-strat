"""Compact live-recorder raw JSONL into Parquet for one ET date and check the rebuilt book against REST.

    uv run python scripts/compact.py --date 2026-12-07
    uv run python scripts/compact.py --date 2026-12-06 --root data/raw_check

Writes <root>/parquet/<table>/<date>.parquet (pm_book_live, pm_rest_books, pm_trades_live, alpaca_quotes_live,
alpaca_trades_live, gaps) and <root>/reports/compact_check_<date>.md. Exit code 1 if the check fails.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from pmedge.config import REPO_ROOT, load_settings
from pmedge.store.compact import DEFAULT_TABLES, compact_day, render_summary, rest_ok
from pmedge.timeutil import parse_date


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--date", required=True, help="ET date YYYY-MM-DD")
    p.add_argument("--root", default=None, help="data root (default: config data.root)")
    p.add_argument("--config", default=None)
    p.add_argument(
        "--lookback-hours", type=float, default=3.0, help="raw history read for the carried-in book"
    )
    for k, v in DEFAULT_TABLES.items():
        p.add_argument(f"--{k}-table", default=v, help=f"output table name (default {v})")
    a = p.parse_args()
    cfg = load_settings(a.config)
    root = Path(a.root) if a.root else cfg.data.root_path
    if not root.is_absolute():
        root = REPO_ROOT / root
    tables = {k: getattr(a, f"{k}_table") for k in DEFAULT_TABLES}
    s = compact_day(
        root, parse_date(a.date), cfg.market.yes_token, cfg.market.no_token, tables, a.lookback_hours
    )
    print(render_summary(s))
    print("report:", s.get("report"))
    ok = rest_ok(s)
    print("CHECK", "PASSED" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

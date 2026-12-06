"""Build features/YYYY-MM-DD.parquet for every trading day in a range that has inputs.

Run:  uv run python scripts/build_features.py --start 2026-09-22 --end 2026-12-07 [--config path]
"""

from __future__ import annotations

import argparse
import time

from pmedge.config import load_settings
from pmedge.features.build import build_features, load_daily_bars, missing_inputs
from pmedge.store.io import write_day
from pmedge.timeutil import trading_days


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--config", default=None)
    args = ap.parse_args(argv)

    cfg = load_settings(args.config)
    root = cfg.data.root_path
    daily = load_daily_bars(root)
    t0 = time.time()
    built = skipped = 0
    for day in trading_days(args.start, args.end):
        miss = missing_inputs(root, day)
        if miss:
            print(f"{day}: skipped, missing {', '.join(miss)}")
            skipped += 1
            continue
        df = build_features(cfg, day, root, daily=daily)
        write_day(root, "features", day, df)
        print(f"{day}: {len(df)} rows, {int(df['is_valid'].sum())} valid")
        built += 1
    print(f"built {built} days, skipped {skipped}, {time.time() - t0:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

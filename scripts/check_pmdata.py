"""Check pmdata books (Yes, and No by mirroring) against Predexon snapshots at the same moments.

uv run python scripts/check_pmdata.py [--predexon-table pm_book_events_predexon] [--tol-s 1]
For every cached pmdata UTC day and each Predexon snapshot inside it: does any pmdata book state within +-tol
seconds match Predexon's top 5 levels (both outcomes)?
"""

from __future__ import annotations

import argparse
from datetime import date, timedelta

import polars as pl

from pmedge.config import load_settings
from pmedge.data.pmdata import raw_path, to_book_events
from pmedge.store.book import BookReplay
from pmedge.store.io import read_days
from pmedge.timeutil import NS


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--predexon-table", default="pm_book_events_predexon")
    ap.add_argument("--tol-s", type=float, default=1.0)
    a = ap.parse_args()
    cfg = load_settings()
    root = cfg.data.root_path
    files = sorted((root / "raw" / "pmdata").glob("*.parquet"))
    tot = {"yes": [0, 0], "no": [0, 0]}
    for f in files:
        d = date.fromisoformat(f.stem)
        ev = to_book_events(pl.read_parquet(raw_path(root, d)), cfg.market.yes_token, cfg.market.no_token)
        pm = BookReplay(ev)
        px = read_days(root, a.predexon_table, [d - timedelta(days=1), d, d + timedelta(days=1)])
        lo, hi = ev["ts_recv"].min(), ev["ts_recv"].max()
        px = px.filter(pl.col("ts_recv").is_between(lo + 5 * NS, hi))
        pr = BookReplay(px)
        line = [str(d)]
        for o in ("yes", "no"):
            n = ok = 0
            for t in pr.update_times(o):
                # Any pmdata book state within +-tol of the Predexon snapshot (books change many times a second).
                b1 = pr.at(t, o)
                w = int(a.tol_s * NS)
                start = pm.at(t - w, o)
                if start is None:
                    continue
                states = [start, *pm.iter_updates(o, t - w, t + w)]
                n += 1
                ok += any(b1.bids[:5] == b.bids[:5] and b1.asks[:5] == b.asks[:5] for b in states)
            tot[o][0] += n
            tot[o][1] += ok
            line.append(f"{o}: {ok}/{n} top-5 match")
        print("  ".join(line))
    for o, (n, ok) in tot.items():
        print(f"TOTAL {o}: {ok}/{n} ({100 * ok / n:.1f}%)" if n else f"TOTAL {o}: no overlap")


if __name__ == "__main__":
    main()

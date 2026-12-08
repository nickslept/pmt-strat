"""Download pmdata.dev books and build pm_book_events (pmdata only).

uv run python scripts/load_pmdata.py --start 2026-09-22 --end 2026-12-07 [--no-download]

1. Downloads every released UTC day in range (>= 21 days old) not already cached in data/raw/pmdata/.
2. Converts to PM_BOOK_EVENTS (Yes book + mirrored No book), split by ET date -> table pm_book_pmdata.
3. Assembles pm_book_events per ET date from pmdata. A trading day is used only if the UTC day covering its
   session (09:30-16:00 ET falls inside one UTC day) is downloaded; otherwise any old pm_book_events file for it is
   removed, so nothing downstream runs on another source (Nick, Dec 6: pmdata only). Days are added as pmdata
   releases them (21 days after the day).
   --carry-book (used for the December market): each ET date starts with a snapshot at 00:00 ET of the previous
   date's closing book (full depth), because older pmdata files do not open with a full book. Off by default so
   the June market's data is built exactly as before.

uv run python scripts/load_pmdata.py --config config/december.yaml --start 2026-03-15 --end 2026-11-14 --carry-book
   Writes data/reports/book_sources.csv (date, source, rows, max gap between updates in the session, minutes).
"""

from __future__ import annotations

import argparse
import logging
from datetime import date, timedelta

import httpx
import polars as pl

from pmedge.config import load_settings, secret
from pmedge.data.pmdata import RELEASE_LAG_DAYS, download, et_partitions, raw_path, to_book_events
from pmedge.store.book import BookReplay
from pmedge.store.io import read_days, table_path, write_day
from pmedge.timeutil import NS, et_ns, is_trading_day, parse_date, session_times

log = logging.getLogger("load_pmdata")


def _with_carry(ev: pl.DataFrame, carry: dict, d: date, cfg) -> pl.DataFrame:
    """Prepend the previous date's closing book as a snapshot at 00:00 ET of d."""
    if not carry:
        return ev
    t0 = et_ns(d, "00:00")
    tok = {"yes": cfg.market.yes_token, "no": cfg.market.no_token}
    rows = [
        {
            "ts_exch": t0,
            "ts_recv": t0,
            "asset_id": tok[o],
            "outcome": o,
            "event": "snapshot",
            "side": side,
            "price": p,
            "size": sz,
        }  # fmt: skip
        for o, (bids, asks) in carry.items()
        for side, levels in (("bid", bids), ("ask", asks))
        for p, sz in levels
    ]
    if not rows:
        return ev
    snap = pl.DataFrame(rows, schema=ev.schema)
    return pl.concat([snap, ev.filter(pl.col("ts_recv") > t0)])


def _closing_book(ev: pl.DataFrame) -> dict:
    rp = BookReplay(ev, depth=None)
    out = {}
    for o in ("yes", "no"):
        b = rp.at(int(ev["ts_recv"].max()), o)
        if b is not None:
            out[o] = (b.bids, b.asks)
    return out


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2026-09-22")
    ap.add_argument("--end", default="2026-12-07")
    ap.add_argument("--no-download", action="store_true")
    ap.add_argument("--config")
    ap.add_argument("--carry-book", action="store_true")
    a = ap.parse_args()
    cfg = load_settings(a.config)
    root = cfg.data.root_path
    start, end = parse_date(a.start), parse_date(a.end)
    utc_days = [start + timedelta(days=i) for i in range((end - start).days + 2)]
    released = date.today() - timedelta(days=RELEASE_LAG_DAYS)

    if not a.no_download:
        key = secret("PMDATA_API_KEY")
        n_new = 0
        with httpx.Client(timeout=120) as client:
            for d in utc_days:
                if raw_path(root, d).exists() or d > released:
                    continue
                if download(root, d, cfg.market.pmdata_slug, key, client):
                    n_new += 1
                    log.info("downloaded %s", d)
        log.info("downloads this run: %d", n_new)

    # convert all cached UTC files, partition by ET date
    have = [d for d in utc_days if raw_path(root, d).exists()]
    frames = [
        to_book_events(pl.read_parquet(raw_path(root, d)), cfg.market.yes_token, cfg.market.no_token)
        for d in have
    ]
    if frames:
        for d, part in et_partitions(pl.concat(frames)).items():
            write_day(root, "pm_book_pmdata", d, part)
    have_set = set(have)

    rows = []
    carry: dict[str, tuple] = {}  # outcome -> (bids, asks) closing book of the previous ET date
    d = start
    while d <= end:
        src = None
        if is_trading_day(d) and d in have_set:
            src = "pmdata"
        elif is_trading_day(d):
            stale = table_path(root, "pm_book_events", d)
            if stale.exists():
                stale.unlink()
                log.info("%s: no pmdata yet, removed old pm_book_events", d)
        elif table_path(root, "pm_book_pmdata", d).exists():
            src = "pmdata_partial"  # weekend/evening rows only
        if src:
            ev = read_days(root, "pm_book_pmdata", [d])
            if a.carry_book:
                ev = _with_carry(ev, carry, d, cfg)
                carry = _closing_book(ev)
            write_day(root, "pm_book_events", d, ev)
            gap = None
            if is_trading_day(d) and len(ev):
                s = session_times(d)
                ts = ev.filter(pl.col("ts_recv").is_between(s.open_ns, s.close_ns))["ts_recv"].unique().sort()
                edges = pl.concat([pl.Series([s.open_ns]), ts, pl.Series([s.close_ns])])
                gap = round(float(edges.diff().max()) / NS / 60, 1)
            rows.append(
                {
                    "date": d.isoformat(),
                    "trading_day": is_trading_day(d),
                    "source": src,
                    "rows": len(ev),
                    "max_session_gap_min": gap,
                }
            )
        d += timedelta(days=1)
    rep = pl.DataFrame(rows)
    (root / "reports").mkdir(parents=True, exist_ok=True)
    rep.write_csv(root / "reports" / "book_sources.csv")
    td = rep.filter(pl.col("trading_day"))
    print(
        td.group_by("source").agg(
            pl.len().alias("trading_days"),
            pl.col("date").min().alias("first"),
            pl.col("date").max().alias("last"),
            pl.col("max_session_gap_min").median().alias("median_max_gap_min"),
        )
    )


if __name__ == "__main__":
    main()

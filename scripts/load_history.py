"""Load historical data into data/: Predexon books, Polymarket trades, Alpaca IEX minute mids, daily bars.

    uv run python scripts/load_history.py --start 2026-09-22 --end 2026-12-04 [--only predexon,trades,alpaca,daily]

Idempotent and resumable: Predexon raw responses are cached under data/raw/predexon/<date>/; Alpaca minute
files that already exist are skipped (use --force to rebuild); trades and daily bars are cheap and refetched.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import httpx
import polars as pl

from pmedge.config import load_settings, secret
from pmedge.data import alpaca_hist, pm_trades, predexon
from pmedge.store.io import reference_path, table_path, write_day
from pmedge.timeutil import NS, now_ns, parse_date, session_times, trading_days

log = logging.getLogger("load_history")
STEPS = ("daily", "trades", "predexon", "alpaca")
DAILY_START = date(2015, 1, 1)


def calendar_days(start: date, end: date) -> list[date]:
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


def load_predexon(cfg, root: Path, start: date, end: date) -> None:
    key = secret("PREDEXON_API_KEY")
    limiter = predexon.RateLimiter(1.1)
    tokens = {"yes": cfg.market.yes_token, "no": cfg.market.no_token}
    raw = root / "raw" / "predexon"
    total_rows = total_snaps = 0
    with httpx.Client(timeout=60) as client:
        for d in calendar_days(start, end):
            df = predexon.book_events_for_day(client, key, tokens, d, raw, limiter)
            write_day(root, "pm_book_events", d, df)
            n_snaps = df.select(["ts_exch", "outcome"]).unique().height if len(df) else 0
            total_rows += len(df)
            total_snaps += n_snaps
            log.info("predexon %s: %d snapshots (yes+no), %d level rows", d, n_snaps, len(df))
    log.info("predexon done: %d snapshots, %d rows", total_snaps, total_rows)


def load_trades(cfg, root: Path, start: date, end: date) -> None:
    with httpx.Client(timeout=60) as client:
        recs = pm_trades.fetch_trades(client, cfg.market.condition_id, predexon.RateLimiter(0.5))
    pm_trades.save_raw(recs, root / "raw" / "pm_trades", f"trades_{date.today().isoformat()}")
    df = pm_trades.parse_trades(recs, cfg.market.yes_token, cfg.market.no_token)
    by_day = pm_trades.split_by_date(df)
    empty = df.head(0).drop("et_date")
    n = 0
    for d in calendar_days(start, end):
        part = by_day.get(d, empty)
        write_day(root, "pm_trades", d, part)
        n += len(part)
    log.info("trades: %d fetched in total, %d written for %s..%s", len(df), n, start, end)


def load_daily(cfg, root: Path, end: date) -> pl.DataFrame:
    limiter = alpaca_hist.make_limiter()
    with alpaca_hist.make_client(secret("ALPACA_API_KEY"), secret("ALPACA_SECRET_KEY")) as client:
        bars, feed = alpaca_hist.fetch_daily_bars(client, limiter, cfg.symbols, DAILY_START, end)
    p = reference_path(root, "daily_bars")
    p.parent.mkdir(parents=True, exist_ok=True)
    bars.select([f for f in alpaca_hist.ALPACA_DAILY.names]).write_parquet(p, compression="zstd")
    ath = alpaca_hist.ath_table(bars, cfg.symbols, cfg.thresholds)
    ath.write_csv(p.parent / "ath.csv")
    log.info("daily bars: %d rows (feed=%s) -> %s", len(bars), feed, p)
    for r in ath.iter_rows(named=True):
        log.info("ATH %s", ", ".join(f"{k}={v}" for k, v in r.items()))
    return bars


def load_alpaca(
    cfg, root: Path, start: date, end: date, force: bool, workers: int, parallel_days: int = 2
) -> None:
    bars_p = reference_path(root, "daily_bars")
    bars = pl.read_parquet(bars_p) if bars_p.exists() else None
    limiter = alpaca_hist.make_limiter()  # shared by all days in flight: one 200/min budget
    todo = []
    for d in trading_days(start, end):
        if table_path(root, "alpaca_mid_1m", d).exists() and not force:
            log.info("alpaca %s: exists, skipped", d)
        elif session_times(d).close_ns + 16 * 60 * NS > now_ns():
            log.warning("alpaca %s: session not over 15 minutes ago, skipped", d)
        else:
            todo.append(d)

    with alpaca_hist.make_client(secret("ALPACA_API_KEY"), secret("ALPACA_SECRET_KEY")) as client:

        def one_day(d: date) -> None:
            syms = cfg.symbols
            if bars is not None:
                listed = set(bars.filter(pl.col("date") == d)["symbol"].to_list())
                if listed:
                    syms = [s for s in cfg.symbols if s in listed]
            t0 = time.time()
            df, st = alpaca_hist.mid_1m_for_day(client, limiter, d, syms, workers=workers)
            write_day(root, "alpaca_mid_1m", d, df)
            log.info(
                "alpaca %s: %d rows, %d symbols, %d window calls, streamed %s (%d pages), %d point calls, %.0fs",
                d,
                len(df),
                len(syms),
                st["window_calls"],
                st["streamed"],
                st["stream_pages"],
                st["point_calls"],
                time.time() - t0,
            )

        # Two days in flight so one day's latency-bound streaming overlaps the other's window calls.
        with ThreadPoolExecutor(max_workers=parallel_days) as ex:
            for f in [ex.submit(one_day, d) for d in todo]:
                f.result()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--start", default=None)
    ap.add_argument("--end", default=None)
    ap.add_argument("--only", default=",".join(STEPS), help="comma list of " + ",".join(STEPS))
    ap.add_argument("--force", action="store_true", help="rebuild alpaca minute files that exist")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--config", default=None)
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    cfg = load_settings(a.config)
    root = cfg.data.root_path
    start = parse_date(a.start or cfg.data.history_start)
    end = parse_date(a.end or cfg.data.history_end)
    steps = [s.strip() for s in a.only.split(",") if s.strip()]
    bad = [s for s in steps if s not in STEPS]
    if bad:
        ap.error(f"unknown steps {bad}")
    t0 = time.time()
    for step in STEPS:  # fixed order: daily bars first so alpaca knows which symbols traded each day
        if step not in steps:
            continue
        ts = time.time()
        if step == "daily":
            load_daily(cfg, root, end)
        elif step == "trades":
            load_trades(cfg, root, start, end)
        elif step == "predexon":
            load_predexon(cfg, root, start, end)
        elif step == "alpaca":
            load_alpaca(cfg, root, start, end, a.force, a.workers)
        log.info("step %s took %.0fs", step, time.time() - ts)
    log.info("all done in %.0fs", time.time() - t0)
    return 0


if __name__ == "__main__":
    sys.exit(main())

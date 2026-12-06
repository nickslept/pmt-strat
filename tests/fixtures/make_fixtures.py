"""Build the synthetic fixture day (2026-11-18) used by offline tests.

Run:  uv run python tests/fixtures/make_fixtures.py
Writes tests/fixtures/data/parquet/<table>/<date>.parquet. Deterministic (seeded).
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from pmedge.config import load_settings
from pmedge.schemas import ALPACA_DAILY, conform
from pmedge.store.io import reference_path, write_day
from pmedge.timeutil import NS, et_ns, trading_days

DAY = date(2026, 11, 18)
ROOT = Path(__file__).parent / "data"

# (ET time, yes best bid, yes best ask) for each trade-triggered snapshot.
SNAPS = [
    ("09:31:20", 0.45, 0.48),
    ("10:05:00", 0.47, 0.50),
    ("11:40:10", 0.52, 0.54),
    ("13:15:00", 0.50, 0.53),
    ("14:00:30", 0.44, 0.47),
    ("15:45:05", 0.46, 0.49),
]
LEVEL_SIZES = [425.0, 300.0, 1000.0]


def _ts(hms: str) -> int:
    h, m, s = (int(x) for x in hms.split(":"))
    return et_ns(DAY, "00:00") + (h * 3600 + m * 60 + s) * NS


def book_rows(cfg) -> pa.Table:
    rows = []
    for hms, bid, ask in SNAPS:
        ts = _ts(hms)
        for i, sz in enumerate(LEVEL_SIZES):
            yb, ya = round(bid - 0.01 * i, 2), round(ask + 0.01 * i, 2)
            # Yes book
            rows.append((ts, ts, cfg.market.yes_token, "yes", "snapshot", "bid", yb, sz))
            rows.append((ts, ts, cfg.market.yes_token, "yes", "snapshot", "ask", ya, sz + 25 * (i == 0)))
            # No book mirrors Yes: No bid = 1 - Yes ask, No ask = 1 - Yes bid.
            rows.append(
                (ts, ts, cfg.market.no_token, "no", "snapshot", "bid", round(1 - ya, 2), sz + 25 * (i == 0))
            )
            rows.append((ts, ts, cfg.market.no_token, "no", "snapshot", "ask", round(1 - yb, 2), sz))
    cols = list(zip(*rows, strict=True))
    names = ["ts_exch", "ts_recv", "asset_id", "outcome", "event", "side", "price", "size"]
    return pa.table(dict(zip(names, cols, strict=True)))


def trade_rows(cfg) -> pa.Table:
    rows = []
    for k, (hms, bid, ask) in enumerate(SNAPS):
        ts = _ts(hms) - 2 * NS  # trade lands just before the snapshot
        buy = k % 2 == 0
        rows.append(
            (ts, ts, cfg.market.yes_token, "yes", ask if buy else bid, 50.0 + k, "buy" if buy else "sell")
        )
    names = ["ts_exch", "ts_recv", "asset_id", "outcome", "price", "size", "taker_side"]
    return pa.table(dict(zip(names, list(zip(*rows, strict=True)), strict=True)))


def mid_rows(cfg, rng) -> pa.Table:
    start, end = et_ns(DAY, "09:30"), et_ns(DAY, "16:00")
    grid = list(range(start, end + 1, 60 * NS))
    ts, sym, bid, ask, mid, qts = [], [], [], [], [], []
    for i, s in enumerate(cfg.symbols):
        p0 = 100.0 + 10 * i
        path = p0 * np.exp(np.cumsum(rng.normal(0, 0.0008, len(grid))))
        for t, p in zip(grid, path, strict=True):
            b, a = round(p - 0.01, 2), round(p + 0.01, 2)
            (
                ts.append(t),
                sym.append(s),
                bid.append(b),
                ask.append(a),
                mid.append((a + b) / 2),
                qts.append(t - NS),
            )
    return pa.table({"ts": ts, "symbol": sym, "bid_px": bid, "ask_px": ask, "mid": mid, "quote_ts": qts})


def daily_rows(cfg, rng) -> pa.Table:
    days = trading_days(DAY - timedelta(days=60), DAY - timedelta(days=1))
    rows = []
    closes = {s: 100.0 + 10 * i for i, s in enumerate(cfg.symbols)}
    for d in days:
        for s in cfg.symbols:
            c = closes[s] * float(np.exp(rng.normal(0, 0.02)))
            closes[s] = c
            rows.append((d, s, c, c * 1.01, c * 0.99, c, 1e6))
    names = ["date", "symbol", "open", "high", "low", "close", "volume"]
    return pa.table(dict(zip(names, list(zip(*rows, strict=True)), strict=True)))


def main() -> None:
    cfg = load_settings()
    rng = np.random.default_rng(7)
    write_day(ROOT, "pm_book_events", DAY, book_rows(cfg))
    write_day(ROOT, "pm_trades", DAY, trade_rows(cfg))
    write_day(ROOT, "alpaca_mid_1m", DAY, mid_rows(cfg, rng))
    ref = reference_path(ROOT, "daily_bars")
    ref.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(conform(daily_rows(cfg, rng), ALPACA_DAILY), ref)
    print(f"fixtures written under {ROOT}")


if __name__ == "__main__":
    main()

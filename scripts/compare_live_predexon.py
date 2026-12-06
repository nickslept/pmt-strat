"""Compare Monday's live-recorded books with Predexon's trade-triggered snapshots.

    uv run python scripts/compare_live_predexon.py --date 2026-12-07

Inputs (data root, default data/):
  --live-table       live books from scripts/compact.py (default pm_book_live) + `gaps`
  --predexon-table   Predexon books (default: pm_book_events_predexon if that folder exists, else pm_book_events)
  --trades-table     trades (default: pm_trades_live if it has the day, else pm_trades)
For each trade in market hours (09:30-16:00 ET), per outcome:
  - live book just after the trade (trade ts_recv + --after-ms) vs Predexon's snapshot for that trade (the
    Predexon book nearest the trade within 60 s), and the live book at the Predexon snapshot time vs the snapshot;
    best bid / ask match rate and size differences at the top 3 levels.
  - how much the live book moved between consecutive trades: best bid/ask changes, max excursion.
  - minute grid: share of minutes where the live top of book differs from the last trade-triggered snapshot
    (live book just after the latest trade) and from the Predexon book the backtest would use.
Writes data/reports/live_vs_predexon_<date>.md.
"""

from __future__ import annotations

import argparse
import bisect
import statistics
import sys
from pathlib import Path

import polars as pl

from pmedge.config import REPO_ROOT, load_settings
from pmedge.store.book import Book, BookReplay
from pmedge.store.io import read_days, table_path
from pmedge.timeutil import ET as ET_TZ
from pmedge.timeutil import MIN_NS, NS, et_ns, from_ns, parse_date

WINDOW_NS = 60 * NS


def nearest(times: list[int], t: int, window: int) -> int | None:
    i = bisect.bisect_left(times, t)
    best = None
    for j in (i - 1, i):
        if 0 <= j < len(times) and abs(times[j] - t) <= window:
            if best is None or abs(times[j] - t) < abs(best - t):
                best = times[j]
    return best


def compare_books(a: Book | None, b: Book | None, depth: int = 3) -> dict | None:
    if a is None or b is None:
        return None
    out = {"bid_match": a.best_bid == b.best_bid, "ask_match": a.best_ask == b.best_ask}
    for side in ("bids", "asks"):
        la, lb = getattr(a, side), getattr(b, side)
        for k in range(depth):
            pa_ = la[k] if k < len(la) else (None, 0.0)
            pb_ = lb[k] if k < len(lb) else (None, 0.0)
            out[f"{side}{k + 1}_px_match"] = pa_[0] == pb_[0]
            out[f"{side}{k + 1}_sz_diff"] = abs(pa_[1] - pb_[1])
    return out


def top(b: Book | None) -> tuple | None:
    return None if b is None else (b.best_bid, b.best_ask)


def _rate(xs: list[bool]) -> str:
    return f"{sum(xs)}/{len(xs)} ({100 * sum(xs) / len(xs):.0f}%)" if xs else "n/a"


def _stats(xs: list[float]) -> str:
    if not xs:
        return "n/a"
    return f"median {statistics.median(xs):.2f}, mean {statistics.fmean(xs):.2f}, max {max(xs):.2f}"


def summarize(rows: list[dict]) -> list[str]:
    if not rows:
        return ["(no comparable pairs)"]
    lines = [
        f"- best bid match: {_rate([r['bid_match'] for r in rows])}",
        f"- best ask match: {_rate([r['ask_match'] for r in rows])}",
        f"- both match: {_rate([r['bid_match'] and r['ask_match'] for r in rows])}",
    ]
    for side in ("bids", "asks"):
        for k in range(1, 4):
            lines.append(
                f"- {side[:-1]} level {k}: price match {_rate([r[f'{side}{k}_px_match'] for r in rows])}; "
                f"size |diff| {_stats([r[f'{side}{k}_sz_diff'] for r in rows])}"
            )
    return lines


def run(
    root: Path, d, live_table: str, pred_table: str | None, trades_table: str | None, after_ms: int
) -> str:
    if pred_table is None:
        pred_table = (
            "pm_book_events_predexon"
            if table_path(root, "pm_book_events_predexon", d).exists()
            else "pm_book_events"
        )
    if trades_table is None:
        trades_table = "pm_trades_live" if table_path(root, "pm_trades_live", d).exists() else "pm_trades"
    live = read_days(root, live_table, [d])
    pred = read_days(root, pred_table, [d])
    trades = read_days(root, trades_table, [d])
    gaps = read_days(root, "gaps", [d])
    if len(gaps):
        gaps = gaps.filter(pl.col("source") == "polymarket")
    live_rp, pred_rp = BookReplay(live, gaps), BookReplay(pred)
    open_ns, close_ns = et_ns(d, "09:30"), et_ns(d, "16:00")
    after = after_ms * 1_000_000

    md = [
        f"# Live recorder vs Predexon, {d.isoformat()}",
        "",
        f"Tables: live `{live_table}` ({len(live)} rows), Predexon `{pred_table}` ({len(pred)} rows), "
        f"trades `{trades_table}`, gaps `gaps` ({len(gaps)} polymarket gaps). Market hours 09:30-16:00 ET.",
        "",
    ]
    if len(gaps):
        for g in gaps.iter_rows(named=True):
            md.append(
                f"- gap {from_ns(g['start_ts'], ET_TZ):%H:%M:%S}-{from_ns(g['end_ts'], ET_TZ):%H:%M:%S} ET {g['reason']}"
            )
        md.append("")

    if len(trades):
        tr = trades.filter((pl.col("ts_exch") >= open_ns) & (pl.col("ts_exch") < close_ns))
        # one trade event per (exchange time): a taker order filling several makers gives several rows
        ev = tr.group_by("ts_exch").agg(
            pl.col("ts_recv").max(), pl.col("size").sum(), pl.col("outcome").first()
        )
        ev = ev.sort("ts_exch")
        events = list(zip(ev["ts_exch"].to_list(), ev["ts_recv"].to_list(), strict=True))
    else:
        events = []
    md.append(f"Trade events in market hours: {len(events)} (from {len(trades)} trade rows that day).")
    md.append("")

    for o in ("yes", "no"):
        pred_times = pred_rp.update_times(o)
        if not live_rp.update_times(o):
            md += [f"## {o.upper()}: no live book rows", ""]
            continue
        after_trade, at_pred, snap_used = [], [], 0
        for ts_exch, ts_recv in events:
            t_recv = max(ts_recv, ts_exch)
            pt = nearest(pred_times, ts_exch, WINDOW_NS)
            if pt is None:
                continue
            snap_used += 1
            pb = pred_rp.at(pt, o)
            if (r := compare_books(live_rp.at(t_recv + after, o), pb)) is not None:
                after_trade.append(r)
            if (r := compare_books(live_rp.at(pt, o), pb)) is not None:
                at_pred.append(r)
        md += [
            f"## {o.upper()}",
            "",
            f"Trades with a Predexon snapshot within 60 s: {snap_used} / {len(events)}",
            "",
        ]
        md += [f"### Live book {after_ms} ms after the trade vs Predexon snapshot", ""] + summarize(
            after_trade
        )
        md += ["", "### Live book at the Predexon snapshot time vs Predexon snapshot", ""] + summarize(
            at_pred
        )

        # movement between consecutive trades
        counts, exc_bid, exc_ask, table = [], [], [], []
        for (e0, r0), (e1, r1) in zip(events, events[1:], strict=False):
            t0, t1 = max(e0, r0) + after, max(e1, r1)
            base = live_rp.at(t0, o)
            if base is None:
                continue
            prev, n, mb, ma = top(base), 0, 0.0, 0.0
            for b in live_rp.iter_updates(o, t0, t1):
                cur = top(b)
                if cur != prev:
                    n += 1
                    prev = cur
                if b.best_bid is not None and base.best_bid is not None:
                    mb = max(mb, abs(b.best_bid - base.best_bid))
                if b.best_ask is not None and base.best_ask is not None:
                    ma = max(ma, abs(b.best_ask - base.best_ask))
            counts.append(n)
            exc_bid.append(mb)
            exc_ask.append(ma)
            table.append(
                f"| {from_ns(e0, ET_TZ):%H:%M:%S} | {from_ns(e1, ET_TZ):%H:%M:%S} | {(t1 - t0) / MIN_NS:.1f} | {n} "
                f"| {mb:.3f} | {ma:.3f} |"
            )
        md += ["", "### Live book movement between consecutive trades", ""]
        md += [
            f"- intervals: {len(counts)}",
            f"- best bid/ask changes per interval: {_stats([float(c) for c in counts])}",
            f"- max best-bid excursion from the post-trade book: {_stats(exc_bid)}",
            f"- max best-ask excursion from the post-trade book: {_stats(exc_ask)}",
            "",
            "| from (ET) | to (ET) | minutes | top changes | max bid move | max ask move |",
            "|---|---|---|---|---|---|",
            *table,
        ]

        # minute grid
        trade_t = [max(e, r) + after for e, r in events]
        diff_trade, diff_pred, no_snap, n_min = 0, 0, 0, 0
        for m in range(open_ns, close_ns + 1, MIN_NS):
            lb = live_rp.at(m, o)
            if lb is None or lb.in_gap:
                continue
            n_min += 1
            i = bisect.bisect_right(trade_t, m) - 1
            if i < 0:
                no_snap += 1
            elif top(live_rp.at(trade_t[i], o)) != top(lb):
                diff_trade += 1
            pb = pred_rp.at(m, o)
            if pb is not None and top(pb) != top(lb):
                diff_pred += 1
        md += [
            "",
            "### Minutes where the live top of book differs (1-minute grid, live book outside gaps)",
            "",
            f"- minutes on the grid with a live book: {n_min}",
            f"- before the first trade (no trade-triggered snapshot yet): {no_snap}",
            f"- live top != live book just after the latest trade: {diff_trade} "
            f"({100 * diff_trade / max(1, n_min - no_snap):.0f}% of minutes after the first trade)",
            f"- live top != Predexon book at or before the minute (what the backtest uses): {diff_pred} "
            f"({100 * diff_pred / max(1, n_min):.0f}%)",
            "",
        ]
    return "\n".join(md) + "\n"


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--date", required=True)
    p.add_argument("--root", default=None)
    p.add_argument("--config", default=None)
    p.add_argument("--live-table", default="pm_book_live")
    p.add_argument(
        "--predexon-table",
        default=None,
        help="default pm_book_events_predexon if present, else pm_book_events",
    )
    p.add_argument("--trades-table", default=None, help="default pm_trades_live if present, else pm_trades")
    p.add_argument("--after-ms", type=int, default=2000, help="live book this long after the trade")
    p.add_argument("--out", default=None)
    a = p.parse_args()
    cfg = load_settings(a.config)
    root = Path(a.root) if a.root else cfg.data.root_path
    if not root.is_absolute():
        root = REPO_ROOT / root
    d = parse_date(a.date)
    text = run(root, d, a.live_table, a.predexon_table, a.trades_table, a.after_ms)
    out = Path(a.out) if a.out else root / "reports" / f"live_vs_predexon_{d.isoformat()}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(text)
    print("written:", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())

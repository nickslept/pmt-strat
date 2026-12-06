"""Check the maker queue model against a day of live recording (first run: Monday Dec 7, after compact.py).

    uv run python scripts/check_queue_live.py --date 2026-12-07

No orders are placed (no live trading), so this cannot observe our own fills. It checks the pieces the model
relies on, using the live book (every change, ms timestamps) and the live trade stream:
1. Trades show up in the book: for each trade at the best bid or ask (09:30-16:00 ET), does the size at that
   price fall by about the trade size within --window-ms, and how long does that take? The model applies trades
   before the book updates of the same second, so a long or inconsistent lag would misplace fills.
2. Trades vs cancels at the best levels: shares leaving the best bid / ask by trades vs without a trade
   (cancels). Cancels moving us up is the gap between the "proportional" and "none" cancel rules.
3. Maker probes on the live book: fill rate, win given fill and markouts for both cancel rules, with the live
   trades (ms) and with the Data API trades (whole seconds, what the backtest uses); compared with the pmdata
   days' averages. When pmdata releases this day (21 days later), rerun with --pmdata to compare probes on
   pmdata's book for the same day.
Writes data/reports/queue_check_<date>.md.
"""

from __future__ import annotations

import argparse
import bisect
import statistics

import polars as pl

from pmedge.config import load_settings
from pmedge.labels.maker import label_day_maker, maker_summary
from pmedge.labels.triple_barrier import load_replay
from pmedge.store.book import BookReplay
from pmedge.store.io import available_days, read_days
from pmedge.timeutil import NS, parse_date, session_from_cfg

TOL = 1e-6


def _size(levels, px):
    for p, s in levels:
        if abs(p - px) < TOL:
            return s
    return 0.0


def trade_consistency(replay: BookReplay, trades: pl.DataFrame, start: int, end: int, window_ns: int):
    rows = []
    for ts, o, px, sz in (
        trades.filter(pl.col("ts_recv").is_between(start, end))
        .select("ts_recv", "outcome", "price", "size")
        .iter_rows()
    ):
        before = replay.at(ts - 1, o)
        if before is None or before.best_bid is None or before.best_ask is None:
            continue
        if abs(px - before.best_bid) < TOL:
            side = "bids"
        elif abs(px - before.best_ask) < TOL:
            side = "asks"
        else:
            rows.append({"ts": ts, "outcome": o, "where": "inside/through", "lag_ms": None, "ratio": None})
            continue
        lvl0 = _size(getattr(before, side), px)
        times = replay.update_times(o)
        i = bisect.bisect_left(times, ts - window_ns)
        lag, ratio = None, None
        while i < len(times) and times[i] <= ts + window_ns:
            b = replay.at(times[i], o)
            drop = lvl0 - _size(getattr(b, side), px)
            if drop >= 0.5 * sz:
                lag, ratio = (times[i] - ts) / 1e6, drop / sz
                break
            i += 1
        rows.append({"ts": ts, "outcome": o, "where": side, "lag_ms": lag, "ratio": ratio})
    return pl.DataFrame(rows, infer_schema_length=None)


def trades_vs_cancels(replay: BookReplay, trades: pl.DataFrame, start: int, end: int) -> dict:
    out = {}
    for o in ("yes", "no"):
        tr = trades.filter((pl.col("outcome") == o) & pl.col("ts_recv").is_between(start, end))
        traded = {"bids": 0.0, "asks": 0.0}
        left = {"bids": 0.0, "asks": 0.0}
        prev = replay.at(start, o)
        tl = sorted(zip(tr["ts_recv"].to_list(), tr["price"].to_list(), tr["size"].to_list(), strict=True))
        j = 0
        for b in replay.iter_updates(o, start, end):
            while j < len(tl) and tl[j][0] <= b.ts_book:
                ts, px, sz = tl[j]
                if prev is not None and prev.best_bid is not None and abs(px - prev.best_bid) < TOL:
                    traded["bids"] += sz
                elif prev is not None and prev.best_ask is not None and abs(px - prev.best_ask) < TOL:
                    traded["asks"] += sz
                j += 1
            if prev is not None:
                for side, best in (("bids", prev.best_bid), ("asks", prev.best_ask)):
                    if best is None:
                        continue
                    d = _size(getattr(prev, side), best) - _size(getattr(b, side), best)
                    if d > 0:
                        left[side] += d
            prev = b
        out[o] = {
            s: {
                "left_best": left[s],
                "traded": traded[s],
                "cancel_share": (left[s] - traded[s]) / left[s] if left[s] else None,
            }
            for s in ("bids", "asks")
        }
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--config")
    ap.add_argument("--live-table", default="pm_book_live")
    ap.add_argument("--live-trades", default="pm_trades_live")
    ap.add_argument("--window-ms", type=int, default=2000)
    ap.add_argument("--pmdata", action="store_true", help="also run probes on pmdata's book for this day")
    a = ap.parse_args()
    cfg = load_settings(a.config)
    root = cfg.data.root_path
    d = parse_date(a.date)
    sess = session_from_cfg(d, cfg)
    ev = read_days(root, a.live_table, [d])
    if not len(ev):
        raise SystemExit(f"no {a.live_table} for {d}: run scripts/compact.py --date {d} first")
    gaps = read_days(root, "gaps", [d])
    if len(gaps):
        gaps = gaps.filter(pl.col("source") == "polymarket")
    live = BookReplay(ev, gaps, depth=20)
    ltr = read_days(root, a.live_trades, [d])
    api = read_days(root, "pm_trades", [d])
    start, end = sess.open_ns, sess.close_ns

    L = [f"# Queue model check on live recording, {d}\n"]
    L.append("## 1. Do trades show up in the book?\n")
    tc = trade_consistency(live, ltr, start, end, a.window_ms * NS // 1000)
    if len(tc):
        at = tc.filter(pl.col("where") != "inside/through")
        seen = at.filter(pl.col("lag_ms").is_not_null())
        lags = seen["lag_ms"].to_list()
        L.append(
            f"{len(tc)} live trades in market hours; {len(at)} at the best bid or ask before the trade, "
            f"{len(tc) - len(at)} inside the spread or through it. Of those at the best price, "
            f"{len(seen)} ({100 * len(seen) / max(len(at), 1):.0f}%) show the level falling by at least half the trade "
            f"size within ±{a.window_ms} ms."
        )
        if lags:
            L.append(
                f"Lag from trade to book change: median {statistics.median(lags):.0f} ms, "
                f"min {min(lags):.0f}, max {max(lags):.0f}. Size fall / trade size: median "
                f"{statistics.median(seen['ratio'].to_list()):.2f}.\n"
            )
    else:
        L.append("No live trades in market hours.\n")
    L.append("## 2. Shares leaving the best bid / ask: trades vs cancels\n")
    L.append("| outcome | side | left best level | traded | cancel share |\n|---|---|---|---|---|")
    for o, sides in trades_vs_cancels(live, ltr, start, end).items():
        for s, v in sides.items():
            cs = "n/a" if v["cancel_share"] is None else f"{100 * v['cancel_share']:.0f}%"
            L.append(f"| {o} | {s} | {v['left_best']:,.0f} | {v['traded']:,.0f} | {cs} |")
    L.append(
        "\nA high cancel share means most queue movement is cancels, so the choice between the proportional and "
        "no-credit rules matters a lot for fill rates.\n"
    )
    L.append("## 3. Maker probes (1-share bid each minute)\n")
    hist_days = available_days(root, "maker_labels")
    runs = []
    for credit in ("proportional", "none"):
        for name, trades in (("live trades (ms)", ltr), ("Data API trades (s)", api)):
            if len(trades):
                runs.append((f"live book, {name}, {credit}", label_day_maker(live, trades, cfg, d, credit)))
        if a.pmdata:
            pm = load_replay(root, d)
            runs.append((f"pmdata book, Data API trades, {credit}", label_day_maker(pm, api, cfg, d, credit)))
        hist = read_days(root, "maker_labels" if credit == "proportional" else "maker_labels_none", hist_days)
        if len(hist):
            runs.append((f"pmdata days average ({len(hist_days)} days), {credit}", hist))
    for name, df in runs:
        L.append(f"### {name}\n")
        s = maker_summary(df)
        L.append("| " + " | ".join(s.columns) + " |\n|" + "---|" * len(s.columns))
        for r in s.iter_rows():
            L.append("| " + " | ".join(f"{v:.3f}" if isinstance(v, float) else str(v) for v in r) + " |")
        L.append("")
    out = root / "reports" / f"queue_check_{d}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(L), encoding="utf-8")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()

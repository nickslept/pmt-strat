"""Backtest of the midpoint-move regression: buy Yes when the predicted up move beats the round-trip cost, buy No
when the predicted down move does, else nothing. Exit at the horizon, on the stop, or at the closing exit.

Reuses the taker engine's pieces: BookLedger fills (best ask only on entry, walking the bids on exit, our fills
deplete the book), Portfolio lots, check_lot_exits for the stop (take-profit disabled: target = inf) and eod_exit
for the 15:50 merge-vs-sell exit.

Per decision grid time t (acted on at t + latency with the book then in force), for outcome o with book B_o:
  expected gain per share  g_yes = pred,  g_no = -pred      (pred = predicted Yes mid move over the horizon)
  round-trip cost per share c_o = spread(B_o) + fee(ask_o) + fee(bid_o)
  buy o if g_o - c_o > margin (at most one side per minute; the larger edge wins).
Entering at the ask and leaving at the bid h minutes later earns (mid' - mid) - spread/2 - spread'/2 - fees, so
c_o uses today's spread for both halves. Size: `shares` fixed per entry, capped by the best-ask size, room under
max_position_per_side, and skipped under min_order_shares. Lots stack (one per minute at most).

Events in time order; at equal times: book updates (stop checks) < horizon exits < entries < closing exit.
A horizon exit sells the lot into the bids of the book in force at entry_ts + h (fill time + h); if the bids are
too thin, the rest stays open and is retried on the next book update, and finally at the closing exit.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import numpy as np
import polars as pl
import pyarrow as pa

from pmedge.backtest.exit import check_lot_exits, eod_exit
from pmedge.backtest.fills import BookLedger
from pmedge.backtest.lots import Portfolio
from pmedge.fees import fee_per_share
from pmedge.labels.triple_barrier import load_replay
from pmedge.schemas import EQUITY_DAILY, TRADE_LOG
from pmedge.store.book import BookReplay
from pmedge.timeutil import MIN_NS, NS, minute_grid, session_from_cfg

OUTCOMES = ("yes", "no")


@dataclass(frozen=True)
class MoveRule:
    horizon_min: int
    shares: float = 50.0
    margin: float = 0.0  # extra edge per share required beyond the round-trip cost
    use_stop: bool = True


@dataclass
class MoveResult:
    trade_log: pl.DataFrame
    equity_daily: pl.DataFrame
    decisions: pl.DataFrame


def to_tick(px: float, tick: float) -> float:
    nd = max(0, round(-math.log10(tick)))
    return round(round(px / tick) * tick, nd)


def round_trip_cost(book, rate: float) -> float | None:
    if book is None or book.best_ask is None or book.best_bid is None:
        return None
    return (
        (book.best_ask - book.best_bid)
        + fee_per_share(book.best_ask, rate)
        + fee_per_share(book.best_bid, rate)
    )


def _sell_due(
    port: Portfolio, ledger: BookLedger, replay: BookReplay, ts: int, rate: float, due: dict
) -> None:
    """Sell every lot whose horizon has passed, oldest first, into the book in force at ts."""
    for o in OUTCOMES:
        lots = [lot for lot in port.lots(o) if due.get(lot.lot_id, 1 << 62) <= ts]
        if not lots:
            continue
        book = replay.at(ts, o)
        if book is None or not book.bids:
            continue
        for lot in lots:
            fills = ledger.sell(book, lot.shares, rate, allow_partial=True)
            port.close_sold(lot, fills, ts, "horizon")


def run_move_day(
    cfg, day: date, replay: BookReplay, preds: dict[int, float], port: Portfolio, rule: MoveRule
):
    sess = session_from_cfg(day, cfg)
    tr = cfg.trading
    rate = tr.fee_rate
    tick = getattr(cfg.market, "tick_size", 0.01)
    lat_ns = int(tr.latency_ms) * NS // 1000
    h_ns = rule.horizon_min * MIN_NS
    ledger = BookLedger()
    first_row, first_lot, pnl0 = len(port.rows), port.next_id, port.realised
    due: dict[int, int] = {}

    events: list[tuple[int, int, object]] = []
    for o in OUTCOMES:
        events += [(u, 0, o) for u in replay.update_times(o) if sess.open_ns < u <= sess.exit_ns]
    events += [
        (t + lat_ns, 2, t)
        for t in minute_grid(sess.open_ns, sess.last_entry_ns, cfg.grid.snapshot_interval_s)
    ]
    events.sort(key=lambda e: (e[0], e[1]))

    decisions = []
    pending_exits: list[int] = []  # due times not yet processed, sorted

    def flush_exits(upto: int, kind_now: int) -> None:
        # horizon exits with due time < upto, or == upto when the current event ranks after exits (entries)
        while pending_exits and (pending_exits[0] < upto or (pending_exits[0] == upto and kind_now > 1)):
            ts = pending_exits.pop(0)
            if ts <= sess.exit_ns:
                _sell_due(port, ledger, replay, ts, rate, due)

    for ts, kind, payload in events:
        flush_exits(ts, kind)
        if kind == 0:
            if port.lots(payload):
                if rule.use_stop:
                    check_lot_exits(port, ledger, replay.at(ts, payload), rate)
                # retry horizon lots that did not fully sell earlier
                if any(due.get(lot.lot_id, 1 << 62) <= ts for lot in port.lots(payload)):
                    _sell_due(port, ledger, replay, ts, rate, due)
            continue
        t = payload
        pred = preds.get(t)
        row = {
            "ts": t,
            "pred": pred,
            "action": "skip",
            "outcome": None,
            "edge": None,
            "cost": None,
            "shares": 0.0,
        }
        if pred is None or not np.isfinite(pred):
            row["action"] = "no_prediction"
            decisions.append(row)
            continue
        best = None
        for o, g in (("yes", pred), ("no", -pred)):
            book = replay.at(t + lat_ns, o)
            c = round_trip_cost(book, rate)
            if c is None:
                continue
            edge = g - c
            if best is None or edge > best[1]:
                best = (o, edge, c, book)
        if best is None:
            row["action"] = "no_book"
            decisions.append(row)
            continue
        o, edge, c, book = best
        row.update(outcome=o, edge=edge, cost=c)
        if edge <= rule.margin:
            decisions.append(row)
            continue
        q = ledger.ask_quote(book, tr.fill_fraction)
        room = max(tr.max_position_per_side - port.held(o), 0.0)
        n = float(min(rule.shares, q.available if q else 0.0, room))
        if q is None or n < tr.min_order_shares:
            row["action"] = "too_small"
            decisions.append(row)
            continue
        fill = ledger.buy(book, q.price, n, rate)
        stop = max(to_tick(q.price - tr.stop_distance, tick), 0.0) if rule.use_stop else -1.0
        lot = port.open(
            outcome=o,
            entry_ts=t,
            fill_ts=t + lat_ns,
            entry_px=q.price,
            shares=n,
            entry_fee_ps=fill.fee / n,
            target_px=float("inf"),
            stop_px=stop,
            entry_book_age_s=(t - book.ts_book) / NS,
            p_cal=float(pred),
        )
        d = t + lat_ns + h_ns
        due[lot.lot_id] = d
        if d not in pending_exits:
            pending_exits.append(d)
            pending_exits.sort()
        row.update(action="buy", shares=n)
        decisions.append(row)
    flush_exits(sess.exit_ns + 1, 0)
    if port.open_lots:
        eod_exit(port, ledger, replay, sess.exit_ns, rate)

    day_rows = port.rows[first_row:]
    held_ns = sum(r["entry_px"] * r["shares"] * (r["exit_ts"] - r["entry_ts"]) for r in day_rows)
    eq = {
        "date": day,
        "pnl": port.realised - pnl0,
        "equity": port.equity,
        "exposure": held_ns / (sess.exit_ns - sess.open_ns) / port.bankroll,
        "n_trades": port.next_id - first_lot,
    }
    return decisions, eq


def run_move_backtest(
    cfg,
    predictions: pl.DataFrame,
    root: Path,
    rule: MoveRule,
    col: str = "pred_raw",
    days: list[date] | None = None,
    replays: dict[date, BookReplay] | None = None,
) -> MoveResult:
    """`predictions` needs ts, day and `col` (predicted Yes mid move over rule.horizon_min)."""
    days = sorted(days or predictions["day"].unique().to_list())
    preds = {int(t): float(v) for t, v in predictions.select("ts", col).iter_rows()}
    port = Portfolio(bankroll=cfg.trading.bankroll)
    dec, eq_rows = [], []
    for d in days:
        rp = replays[d] if replays and d in replays else load_replay(Path(root), d)
        dd, eq = run_move_day(cfg, d, rp, preds, port, rule)
        dec += dd
        eq_rows.append(eq)
    tl = pl.from_arrow(pa.Table.from_pylist(port.rows, schema=TRADE_LOG)).sort(
        "lot_id", "exit_ts", maintain_order=True
    )
    equity = pl.from_arrow(pa.Table.from_pylist(eq_rows, schema=EQUITY_DAILY))
    decisions = pl.DataFrame(
        dec,
        schema={
            "ts": pl.Int64,
            "pred": pl.Float64,
            "action": pl.String,
            "outcome": pl.String,
            "edge": pl.Float64,
            "cost": pl.Float64,
            "shares": pl.Float64,
        },
        orient="row",
    )
    return MoveResult(tl, equity, decisions)

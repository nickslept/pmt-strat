"""Maker backtest: resting bids at the best bid, resting take-profit asks, taker stops, the same closing exit.

Per decision minute t (session_start .. last_entry), per outcome, using the model's P(win | filled):
- size with fractional Kelly: W = target - entry (target = entry + profit_per_share, maker exit, no fee),
  L = entry - stop + taker fee at the stop; skip if Kelly <= 0 or below min_order_shares;
  shares capped by max_position_per_side minus shares held and shares already bid;
- if tradable: keep the working bid if it already sits at the current best bid (it keeps its queue place),
  otherwise cancel it and bid at the current best bid, at the back of that queue; if not tradable: cancel.
- Fills follow backtest.queue (queue-based, partial fills). Each filled piece becomes a lot with a resting ask
  at its target (back of that queue) and a taker stop when the best bid <= stop (walks the bids).
- At last_entry all bids are cancelled; at exit_time all asks are cancelled and the closing exit runs as in the
  taker backtest (merge pairs vs sell at the bids, remainder sold at the bids).
Maker fee 0 (docs.polymarket.com/trading/fees: makers are never charged); no maker rebate counted.
"""

from __future__ import annotations

import math
from datetime import date
from pathlib import Path

import polars as pl
import pyarrow as pa

from pmedge.backtest.engine import BacktestResult
from pmedge.backtest.exit import eod_exit
from pmedge.backtest.fills import BookLedger, Fill
from pmedge.backtest.lots import Portfolio
from pmedge.backtest.queue import QueueSim, Tape
from pmedge.backtest.sizing import kelly_f, size_lot
from pmedge.fees import fee_per_share, target_bid, to_tick
from pmedge.labels.maker import MARKOUTS_MIN, day_trades, maker_target
from pmedge.labels.triple_barrier import load_replay
from pmedge.schemas import EQUITY_DAILY, TRADE_LOG
from pmedge.timeutil import MIN_NS, NS, et_date, session_from_cfg

OUTCOMES = ("yes", "no")


def _mid(b):
    return None if b is None or b.best_bid is None or b.best_ask is None else (b.best_bid + b.best_ask) / 2


def run_maker_day(
    cfg,
    day: date,
    replay,
    trades: pl.DataFrame,
    preds: dict,
    port: Portfolio,
    cancel_credit: str,
    hold_bids: bool = False,
    taker_preds: dict | None = None,
):
    sess = session_from_cfg(day, cfg)
    tr = cfg.trading
    rate = tr.fee_rate
    tick = cfg.market.tick_size
    lat = int(tr.latency_ms) * NS // 1000
    step = cfg.grid.snapshot_interval_s * NS
    tape = Tape.build(replay, trades, sess.open_ns - 60 * NS, sess.exit_ns)
    sim = QueueSim(replay, cancel_credit)
    ledger = BookLedger()
    first_row, first_lot, pnl0 = len(port.rows), port.next_id, port.realised
    bid_order: dict[str, int | None] = {o: None for o in OUTCOMES}
    exit_order: dict[int, int] = {}  # lot_id -> oid
    taker_lots: set[int] = set()
    decisions, fills = [], []
    grid = range(sess.open_ns, sess.last_entry_ns + 1, step)
    events = sorted([*tape.events, *[(t + lat, -1, None, t) for t in grid]], key=lambda e: (e[0], e[1]))
    bids_open = True

    def take(t: int, ts: int, o: str, cur, f_maker: float, row: dict) -> bool:
        """Combined mode: buy at the ask now (taker rules) if the taker model's Kelly fraction beats the maker's."""
        pt = taker_preds.get((t, o))
        book = replay.at(ts, o)
        if pt is None or book is None or pt < tr.entry_threshold:
            return False
        q = ledger.ask_quote(book, tr.fill_fraction)
        if q is None:
            return False
        target = target_bid(q.price, tr.profit_per_share, rate, tick)
        if not math.isfinite(target):
            return False
        stop = max(to_tick(q.price - tr.stop_distance, tick), 0.0)
        room = max(tr.max_position_per_side - port.held(o) - (cur.shares if cur else 0.0), 0.0)
        sz = size_lot(
            pt,
            q.price,
            stop,
            profit_per_share=tr.profit_per_share,
            rate=rate,
            kelly_fraction=tr.kelly_fraction,
            equity=port.equity,
            ask_cap=q.available,
            position_room=room,
            min_order=tr.min_order_shares,
        )
        if sz.reason is not None or sz.f_star <= f_maker:
            return False
        if cur is not None:
            sim.cancel(cur.oid)
            bid_order[o] = None
        fill = ledger.buy(book, q.price, sz.shares, rate)
        lot = port.open(
            outcome=o,
            entry_ts=t,
            fill_ts=ts,
            entry_px=q.price,
            shares=sz.shares,
            entry_fee_ps=fill.fee / sz.shares,
            target_px=target,
            stop_px=stop,
            entry_book_age_s=(ts - book.ts_book) / NS,
            p_cal=pt,
        )
        taker_lots.add(lot.lot_id)
        row.update(p_cal=pt, action="take", price=q.price, shares=sz.shares, reason=None)
        decisions.append(row)
        return True

    def decide(t: int, ts: int, o: str) -> None:
        row = {
            "ts": t,
            "outcome": o,
            "p_cal": None,
            "action": "cancel",
            "price": None,
            "shares": 0.0,
            "reason": None,
        }
        p = preds.get((t, o))
        book = sim.book[o] or replay.at(ts, o)
        sim.book[o] = book
        oid = bid_order[o]
        cur = sim.orders.get(oid) if oid else None
        if p is None and taker_preds is not None and book is not None:
            if take(t, ts, o, cur, -1.0, row):
                return
        if p is None or book is None or book.best_bid is None:
            row["reason"] = "no_prediction" if p is None else "no_book"
        else:
            row["p_cal"] = p
            e = book.best_bid
            stop_px = to_tick(e - tr.stop_distance, tick)
            win = maker_target(e, tr.profit_per_share, tick) - e
            loss = e - stop_px + fee_per_share(max(stop_px, 0.0), rate)
            f = kelly_f(p, win, loss) if win > 0 else -1.0
            room = tr.max_position_per_side - port.held(o) - (cur.shares if cur else 0.0)
            kelly_sh = math.floor(tr.kelly_fraction * f * port.equity / loss) if f > 0 and loss > 0 else 0
            if taker_preds is not None:
                f_maker = f if p >= tr.entry_threshold else -1.0
                if take(t, ts, o, cur, f_maker, row):
                    return
            if hold_bids and cur is not None and abs(cur.price - e) < 1e-9:
                row.update(action="keep", price=e, shares=cur.shares)
                decisions.append(row)
                return
            if p < tr.entry_threshold:
                row["reason"] = "below_threshold"
            elif f <= 0:
                row["reason"] = "no_edge"
            elif cur is not None and abs(cur.price - e) < 1e-9:
                row.update(action="keep", price=e, shares=cur.shares)
                decisions.append(row)
                return
            else:
                room += cur.shares if cur else 0.0
                sh = float(min(kelly_sh, math.floor(room)))
                if sh < tr.min_order_shares:
                    row["reason"] = "min_order"
                else:
                    if cur is not None:
                        sim.cancel(cur.oid)
                    new = sim.place(ts, o, "bid", e, sh, tag=("entry", t, p))
                    bid_order[o] = new.oid
                    row.update(action="bid" if cur is None else "reprice", price=e, shares=sh, reason=None)
                    decisions.append(row)
                    return
        if cur is not None:
            sim.cancel(cur.oid)
            bid_order[o] = None
        else:
            row["action"] = "none"
        decisions.append(row)

    for ev in events:
        ts, kind = ev[0], ev[1]
        if bids_open and ts > sess.last_entry_ns + lat:
            bids_open = False
            for o in OUTCOMES:
                if bid_order[o] in sim.orders:
                    sim.cancel(bid_order[o])
                bid_order[o] = None
        if ts > sess.exit_ns:
            break
        if kind == -1:
            for o in OUTCOMES:
                decide(ev[3], ts, o)
            continue
        for f in sim.on_event(ev):
            tag = f.order.tag
            o = f.order.outcome
            if tag[0] == "entry":
                _, t, p = tag
                e = f.price
                lot = port.open(
                    outcome=o,
                    entry_ts=t,
                    fill_ts=f.ts,
                    entry_px=e,
                    shares=f.shares,
                    entry_fee_ps=0.0,
                    target_px=maker_target(e, tr.profit_per_share, tick),
                    stop_px=to_tick(e - tr.stop_distance, tick),
                    entry_book_age_s=0.0,
                    p_cal=p,
                )
                x = sim.place(f.ts, o, "ask", lot.target_px, f.shares, tag=("exit", lot.lot_id))
                exit_order[lot.lot_id] = x.oid
                fills.append(
                    {
                        "lot_id": lot.lot_id,
                        "outcome": o,
                        "fill_ts": f.ts,
                        "price": e,
                        "shares": f.shares,
                        "reason": f.reason,
                    }
                )
            else:
                lot = next((lt for lt in port.open_lots if lt.lot_id == tag[1]), None)
                if lot is not None:
                    port.close_sold(lot, [Fill(f.price, min(f.shares, lot.shares), 0.0)], f.ts, "take_profit")
                    if lot.shares <= 1e-9:
                        exit_order.pop(lot.lot_id, None)
        if kind == 1:
            o, book = ev[2], ev[3]
            if book.best_bid is None:
                continue
            for lot in [lt for lt in port.lots(o) if lt.fill_ts < ts]:
                bb = ledger.effective(book).best_bid
                if bb is None:
                    break
                if bb <= lot.stop_px + 1e-9:
                    reason = "stop"
                elif lot.lot_id in taker_lots and bb >= lot.target_px - 1e-9:
                    reason = "take_profit"
                else:
                    continue
                oid = exit_order.pop(lot.lot_id, None)
                if oid is not None:
                    sim.cancel(oid)
                port.close_sold(lot, ledger.sell(book, lot.shares, rate, allow_partial=True), ts, reason)
    for oid in list(exit_order.values()):
        sim.cancel(oid)
    if port.open_lots:
        eod_exit(port, ledger, replay, sess.exit_ns, rate)
    for fr in fills:
        for m in MARKOUTS_MIN:
            mid = _mid(replay.at(fr["fill_ts"] + m * MIN_NS, fr["outcome"]))
            fr[f"mark_{m}m"] = None if mid is None else mid - fr["price"]
    rows = port.rows[first_row:]
    held_ns = sum(r["entry_px"] * r["shares"] * (r["exit_ts"] - r["entry_ts"]) for r in rows)
    eq = {
        "date": day,
        "pnl": port.realised - pnl0,
        "equity": port.equity,
        "exposure": held_ns / (sess.exit_ns - sess.open_ns) / port.bankroll,
        "n_trades": port.next_id - first_lot,
    }
    return decisions, rows, eq, fills


def run_maker_backtest(
    cfg,
    predictions: pl.DataFrame,
    root: Path | str,
    days: list[date] | None = None,
    cancel_credit: str = "proportional",
    hold_bids: bool = False,
    taker_predictions: pl.DataFrame | None = None,
):
    """Returns (BacktestResult, fills DataFrame with markouts).

    hold_bids: keep a resting bid while the best bid stays at its price even if the signal drops (used for the
    oracle, whose 1-minute labels would otherwise cancel a bid a minute after placing it).
    taker_predictions: combined mode. Each minute and outcome, if the taker model (P(win) buying at the ask now,
    taker rules: target_bid after both fees, sell into the bids) gives a tradable lot whose Kelly fraction beats
    the maker model's, we buy at the ask instead of bidding (any resting bid is cancelled). Taker lots exit on the
    bid at their target; maker lots through their resting sell; both share the stop and the closing exit."""
    root = Path(root)
    preds = {(t, o): p for t, o, p in predictions.select("ts", "outcome", "p_cal").iter_rows()}
    tpreds = None
    if taker_predictions is not None:
        tpreds = {(t, o): p for t, o, p in taker_predictions.select("ts", "outcome", "p_cal").iter_rows()}
    if days is None:
        days = sorted({et_date(t) for t in predictions["ts"].to_list()})
    port = Portfolio(bankroll=cfg.trading.bankroll)
    dec, rows, eqs, fills = [], [], [], []
    for d in days:
        a, b, c, f = run_maker_day(
            cfg, d, load_replay(root, d), day_trades(root, d), preds, port, cancel_credit, hold_bids, tpreds
        )
        dec += a
        rows += b
        eqs.append(c)
        fills += f
    tl = pl.from_arrow(pa.Table.from_pylist(rows, schema=TRADE_LOG)).sort(
        "lot_id", "exit_ts", maintain_order=True
    )
    eq = pl.from_arrow(pa.Table.from_pylist(eqs, schema=EQUITY_DAILY))
    return BacktestResult(tl, eq, pl.DataFrame(dec, infer_schema_length=None)), pl.DataFrame(
        fills, infer_schema_length=None
    )

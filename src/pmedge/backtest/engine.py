"""Event-driven backtest over replayed Polymarket books.

Per trading day, events are the union of
  - book updates of each outcome in (session_start, exit_time]  -> per-lot take-profit / stop checks,
  - decision grid points t (session_start .. last_entry, every snapshot_interval_s), acted on at
    t + latency with the book BookReplay.at(t + latency)          -> entries,
  - the closing exit at exit_time                                 -> merge / sell everything.
They run in time order; at equal times book updates come first (the fill book already includes that
update), then entries, then the closing exit. Positions never carry overnight.

Book age for a decision is t - ts_book (decision time, as in the labels). Equity for Kelly is bankroll +
realised P&L to date (across days). Exposure in equity_daily is the time-weighted average dollars at cost
(entry_px * shares, fees excluded) held between session_start and exit_time, divided by bankroll.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path

import numpy as np
import polars as pl
import pyarrow as pa

from pmedge.backtest.exit import check_lot_exits, eod_exit
from pmedge.backtest.fills import BookLedger
from pmedge.backtest.lots import Portfolio
from pmedge.backtest.sizing import size_lot
from pmedge.fees import target_bid, to_tick
from pmedge.schemas import EQUITY_DAILY, PREDICTIONS, TRADE_LOG
from pmedge.store.book import BookReplay
from pmedge.timeutil import NS, et_date, is_trading_day, minute_grid, session_from_cfg

OUTCOMES = ("yes", "no")

DECISIONS_SCHEMA = {
    "ts": pl.Int64,
    "outcome": pl.String,
    "p_cal": pl.Float64,
    "action": pl.String,  # buy | skip
    "skip_reason": pl.String,  # no_prediction | no_book | book_too_old | below_threshold | no_ask | no_target
    #                            | no_edge | min_order
    "book_ts": pl.Int64,
    "book_age_s": pl.Float64,
    "best_ask": pl.Float64,
    "ask_shown": pl.Float64,
    "kelly_f": pl.Float64,
    "kelly_shares": pl.Float64,
    "ask_cap_shares": pl.Float64,
    "position_room": pl.Float64,
    "cap_bound": pl.String,  # kelly | ask_size | position | min_order
    "shares": pl.Float64,
    "lot_id": pl.Int64,
}


@dataclass
class BacktestResult:
    trade_log: pl.DataFrame
    equity_daily: pl.DataFrame
    decisions: pl.DataFrame


def _load_replay(root: Path, day: date) -> BookReplay:
    # Same loader as the labels (previous trading day through `day`), so entry books match label books.
    from pmedge.labels.triple_barrier import load_replay

    return load_replay(root, day)


def _pred_lookup(predictions: pl.DataFrame) -> dict[tuple[int, str], float]:
    if predictions is None or not len(predictions):
        return {}
    p = predictions.select("ts", "outcome", "p_cal").drop_nulls()
    return {(int(t), o): float(v) for t, o, v in p.iter_rows()}


def _days_from_predictions(predictions: pl.DataFrame) -> list[date]:
    if predictions is None or not len(predictions):
        return []
    return sorted({d for d in (et_date(int(t)) for t in predictions["ts"].unique()) if is_trading_day(d)})


def _decide(t, outcome, p, replay, ledger, port, cfg, lat_ns, max_book_age_s) -> dict:
    tr = cfg.trading
    row = dict.fromkeys(DECISIONS_SCHEMA)
    row.update(ts=t, outcome=outcome, p_cal=p, action="skip", shares=0.0)
    if p is None:
        row["skip_reason"] = "no_prediction"
        return row
    book = replay.at(t + lat_ns, outcome)
    if book is None:
        row["skip_reason"] = "no_book"
        return row
    age = (t - book.ts_book) / NS
    row.update(book_ts=book.ts_book, book_age_s=age)
    if max_book_age_s is not None and age > max_book_age_s:
        row["skip_reason"] = "book_too_old"
        return row
    if p < tr.entry_threshold:
        row["skip_reason"] = "below_threshold"
        return row
    q = ledger.ask_quote(book, tr.fill_fraction)
    if q is None:
        row["skip_reason"] = "no_ask"
        return row
    row.update(best_ask=q.price, ask_shown=q.raw_size, ask_cap_shares=q.available)
    tick = cfg.market.tick_size
    target = target_bid(q.price, tr.profit_per_share, tr.fee_rate, tick)
    if not np.isfinite(target):
        row["skip_reason"] = "no_target"
        return row
    stop = max(to_tick(q.price - tr.stop_distance, tick), 0.0)
    room = max(tr.max_position_per_side - port.held(outcome), 0.0)
    sz = size_lot(
        p,
        q.price,
        stop,
        profit_per_share=tr.profit_per_share,
        rate=tr.fee_rate,
        kelly_fraction=tr.kelly_fraction,
        equity=port.equity,
        ask_cap=q.available,
        position_room=room,
        min_order=tr.min_order_shares,
        fixed_shares=tr.fixed_shares,
    )
    row.update(kelly_f=sz.f_star, kelly_shares=sz.kelly_shares, position_room=room, cap_bound=sz.cap_bound)
    if sz.reason is not None:
        row["skip_reason"] = sz.reason
        return row
    fill = ledger.buy(book, q.price, sz.shares, tr.fee_rate)
    lot = port.open(
        outcome=outcome,
        entry_ts=t,
        fill_ts=t + lat_ns,
        entry_px=q.price,
        shares=sz.shares,
        entry_fee_ps=fill.fee / sz.shares,
        target_px=target,
        stop_px=stop,
        entry_book_age_s=age,
        p_cal=p,
    )
    row.update(action="buy", shares=sz.shares, lot_id=lot.lot_id)
    return row


def run_day(cfg, day: date, replay: BookReplay, preds: dict, port: Portfolio, max_book_age_s=None):
    """Run one session. Returns (decision rows, trade rows of this day, equity_daily row dict)."""
    sess = session_from_cfg(day, cfg)
    rate = cfg.trading.fee_rate
    lat_ns = int(cfg.trading.latency_ms) * NS // 1000
    ledger = BookLedger()
    first_row = len(port.rows)
    first_lot = port.next_id
    pnl0 = port.realised

    events: list[tuple[int, int, object]] = []
    for o in OUTCOMES:
        events += [(u, 0, o) for u in replay.update_times(o) if sess.open_ns < u <= sess.exit_ns]
    events += [
        (t + lat_ns, 1, t)
        for t in minute_grid(sess.open_ns, sess.last_entry_ns, cfg.grid.snapshot_interval_s)
    ]
    events.sort(key=lambda e: (e[0], e[1]))

    decisions = []
    for ts, kind, payload in events:
        if kind == 0:
            if port.lots(payload):
                check_lot_exits(port, ledger, replay.at(ts, payload), rate)
        else:
            for o in OUTCOMES:
                decisions.append(
                    _decide(
                        payload, o, preds.get((payload, o)), replay, ledger, port, cfg, lat_ns, max_book_age_s
                    )
                )
    if port.open_lots:
        eod_exit(port, ledger, replay, sess.exit_ns, rate)

    day_rows = port.rows[first_row:]
    held_ns = sum(r["entry_px"] * r["shares"] * (r["exit_ts"] - r["entry_ts"]) for r in day_rows)
    exposure = held_ns / (sess.exit_ns - sess.open_ns) / port.bankroll
    eq = {
        "date": day,
        "pnl": port.realised - pnl0,
        "equity": port.equity,
        "exposure": exposure,
        "n_trades": port.next_id - first_lot,
    }
    return decisions, day_rows, eq


def run_backtest(
    cfg,
    predictions: pl.DataFrame,
    root: Path | str,
    days: list[date] | None = None,
    max_book_age_s: float | None = None,
    replays: dict[date, BookReplay] | None = None,
) -> BacktestResult:
    """Backtest `predictions` (schemas.PREDICTIONS) over `days` (default: trading days in predictions).

    `replays` optionally supplies a prebuilt BookReplay per day (tests, sweeps); otherwise each day is
    loaded from `root` with the labels' loader.
    """
    days = sorted(days) if days is not None else _days_from_predictions(predictions)
    preds = _pred_lookup(predictions)
    port = Portfolio(bankroll=cfg.trading.bankroll)
    all_dec, eq_rows = [], []
    for d in days:
        replay = replays[d] if replays and d in replays else _load_replay(Path(root), d)
        dec, _, eq = run_day(cfg, d, replay, preds, port, max_book_age_s)
        all_dec += dec
        eq_rows.append(eq)
    trade_log = pl.from_arrow(pa.Table.from_pylist(port.rows, schema=TRADE_LOG)).sort(
        "lot_id", "exit_ts", maintain_order=True
    )
    equity = pl.from_arrow(pa.Table.from_pylist(eq_rows, schema=EQUITY_DAILY))
    decisions = (
        pl.DataFrame(all_dec, schema=DECISIONS_SCHEMA, orient="row")
        if all_dec
        else pl.DataFrame(schema=DECISIONS_SCHEMA)
    )
    return BacktestResult(trade_log, equity, decisions)


def dummy_predictions(cfg, root: Path | str | None, days: list[date], seed: int = 0) -> pl.DataFrame:
    """Deterministic random p_cal ~ U(0, 1) on the decision grid, for testing the engine. `root` is unused
    (kept for interface symmetry with real prediction loaders)."""
    rng = np.random.default_rng(seed)
    ts, out = [], []
    for d in sorted(days):
        sess = session_from_cfg(d, cfg)
        for t in minute_grid(sess.open_ns, sess.last_entry_ns, cfg.grid.snapshot_interval_s):
            for o in OUTCOMES:
                ts.append(t)
                out.append(o)
    p = rng.uniform(0.0, 1.0, len(ts))
    tbl = pa.table(
        {
            "ts": ts,
            "outcome": out,
            "p_raw": p,
            "p_cal": p,
            "model_id": ["dummy"] * len(ts),
            "fold_id": ["dummy"] * len(ts),
        },
        schema=PREDICTIONS,
    )
    return pl.from_arrow(tbl)


def save_run(result: BacktestResult, cfg, run_dir: Path | str) -> Path:
    run_dir = Path(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    result.trade_log.write_parquet(run_dir / "trade_log.parquet")
    result.equity_daily.write_parquet(run_dir / "equity_daily.parquet")
    result.decisions.write_parquet(run_dir / "decisions.parquet")
    cfg.dump_json(run_dir / "config.json")
    return run_dir


def summary(result: BacktestResult) -> str:
    tl = result.trade_log
    n_lots = tl["lot_id"].n_unique() if len(tl) else 0
    pnl = float(tl["pnl"].sum()) if len(tl) else 0.0
    shares = float(tl["shares"].sum()) if len(tl) else 0.0
    mix = ""
    if len(tl):
        by = tl.group_by("exit_reason").agg(pl.col("shares").sum()).sort("exit_reason")
        mix = ", ".join(f"{r}: {s / shares:.0%}" for r, s in by.iter_rows())
    days = len(result.equity_daily)
    n_buy = int((result.decisions["action"] == "buy").sum()) if len(result.decisions) else 0
    return (
        f"{days} trading days, {n_lots} lots ({n_buy} buys, {shares:.0f} shares), net P&L ${pnl:,.2f} after fees"
        f" ({pnl / shares * 100 if shares else 0:.2f}c per share). Exit mix by shares: {mix or 'none'}."
    )

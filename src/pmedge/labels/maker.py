"""Maker labels: post a 1-share bid at the best bid each minute and follow it through the queue model.

For each grid time t (session_start .. last_entry) and outcome:
- place a 1-share bid at the best bid of the book at t + latency, at the back of the queue (backtest.queue);
- it rests at that price until filled or last_entry (no repricing here; the backtest reprices);
- once filled at entry price e: a resting 1-share ask at target = e + profit_per_share (maker exit, no fee),
  and a taker stop when the best bid <= e - stop_distance;
- label 1 if the exit ask fills first (take_profit), 0 if stopped or still open at exit_time (cutoff),
  null if the bid never filled (unfilled).
Markouts: the outcome's mid price 1, 5, 15 and 60 minutes after the fill minus the fill price (adverse selection
shows as negative markouts).
"""

from __future__ import annotations

import math
from datetime import date
from pathlib import Path

import polars as pl

from pmedge.backtest.queue import QueueSim, Tape
from pmedge.fees import tick_decimals, to_tick
from pmedge.labels.triple_barrier import load_replay
from pmedge.store.io import read_days, write_day
from pmedge.timeutil import MIN_NS, NS, session_from_cfg

MARKOUTS_MIN = (1, 5, 15, 60)
TICK = 0.01

MAKER_LABELS = pl.Schema(
    {
        "ts": pl.Int64,
        "outcome": pl.String,
        "entry_px": pl.Float64,
        "queue_ahead": pl.Float64,
        "filled": pl.Boolean,
        "fill_ts": pl.Int64,
        "fill_reason": pl.String,
        "target_px": pl.Float64,
        "stop_px": pl.Float64,
        "label": pl.Int8,
        "exit_reason": pl.String,
        "exit_ts": pl.Int64,
        **{f"mark_{m}m": pl.Float64 for m in MARKOUTS_MIN},
    }
)


def maker_target(entry_px: float, profit_per_share: float, tick: float = TICK) -> float:
    """Resting sell price: entry + profit, rounded up to the tick grid (at least one tick above entry)."""
    return round(math.ceil(round((entry_px + profit_per_share) / tick, 6)) * tick, tick_decimals(tick))


def day_trades(root: Path, day: date) -> pl.DataFrame:
    return read_days(root, "pm_trades", [day])


def _mid(book) -> float | None:
    if book is None or book.best_bid is None or book.best_ask is None:
        return None
    return (book.best_bid + book.best_ask) / 2


def label_day_maker(
    replay, trades: pl.DataFrame, cfg, day: date, cancel_credit: str = "proportional"
) -> pl.DataFrame:
    sess = session_from_cfg(day, cfg)
    tr = cfg.trading
    lat = int(tr.latency_ms) * NS // 1000
    step = cfg.grid.snapshot_interval_s * NS
    grid = list(range(sess.open_ns, sess.last_entry_ns + 1, step))
    tape = Tape.build(replay, trades, sess.open_ns - 60 * NS, sess.exit_ns)
    sim = QueueSim(replay, cancel_credit)
    probes: dict[tuple[int, str], dict] = {}
    stops: dict[str, dict[float, set]] = {
        "yes": {},
        "no": {},
    }  # outcome -> stop px -> probe keys in exit phase

    # decisions are applied at t + latency, before tape events at that instant
    decisions = [(t + lat, -1, o, t) for t in grid for o in ("yes", "no")]
    events = sorted([*tape.events, *decisions], key=lambda e: (e[0], e[1]))
    entry_open = True

    def resolve(key, ts, label, reason):
        p = probes[key]
        p.update(label=label, exit_reason=reason, exit_ts=ts)
        p.pop("_exit_oid", None)
        s = stops[key[1]].get(p["stop_px"])
        if s:
            s.discard(key)

    for ev in events:
        ts, kind, outcome = ev[0], ev[1], ev[2]
        if kind == -1:
            if ts > sess.last_entry_ns + lat:
                continue
            t = ev[3]
            book = sim.book[outcome] or replay.at(ts, outcome)
            sim.book[outcome] = book
            if book is None or book.best_bid is None:
                continue
            e = book.best_bid
            o = sim.place(ts, outcome, "bid", e, 1.0, tag=("entry", (t, outcome)))
            probes[(t, outcome)] = {
                "ts": t,
                "outcome": outcome,
                "entry_px": e,
                "queue_ahead": o.ahead,
                "filled": False,
                "fill_ts": None,
                "fill_reason": None,
                "target_px": maker_target(e, tr.profit_per_share, cfg.market.tick_size),
                "stop_px": to_tick(e - tr.stop_distance, cfg.market.tick_size),
                "label": None,
                "exit_reason": "unfilled",
                "exit_ts": None,
                "_oid": o.oid,
            }
            continue
        if entry_open and ts > sess.last_entry_ns + lat:
            entry_open = False
            for p in probes.values():
                if not p["filled"]:
                    sim.cancel(p["_oid"])
        if ts > sess.exit_ns:
            break
        for f in sim.on_event(ev):
            kind_tag, key = f.order.tag
            p = probes[key]
            if kind_tag == "entry":
                p.update(filled=True, fill_ts=f.ts, fill_reason=f.reason, exit_reason="cutoff")
                x = sim.place(f.ts, key[1], "ask", p["target_px"], 1.0, tag=("exit", key))
                p["_exit_oid"] = x.oid
                stops[key[1]].setdefault(p["stop_px"], set()).add(key)
            elif p["label"] is None:
                resolve(key, f.ts, 1, "take_profit")
        if kind == 1:
            bb = ev[3].best_bid
            if bb is None:
                continue
            for sp in [s for s in stops[outcome] if bb <= s + 1e-9]:
                for key in list(stops[outcome][sp]):
                    p = probes[key]
                    if p["label"] is None and p.get("_exit_oid"):
                        sim.cancel(p["_exit_oid"])
                        resolve(key, ts, 0, "stop")
                stops[outcome].pop(sp, None)

    rows = []
    for p in probes.values():
        if p["filled"] and p["label"] is None:
            p.update(label=0, exit_reason="cutoff", exit_ts=sess.exit_ns)
        marks = {}
        for m in MARKOUTS_MIN:
            mid = _mid(replay.at(p["fill_ts"] + m * MIN_NS, p["outcome"])) if p["filled"] else None
            marks[f"mark_{m}m"] = (mid - p["entry_px"]) if mid is not None else None
        rows.append({k: v for k, v in p.items() if not k.startswith("_")} | marks)
    if not rows:
        return pl.DataFrame(schema=MAKER_LABELS)
    return pl.DataFrame(rows, schema=MAKER_LABELS).sort(["ts", "outcome"])


def build_maker_labels(
    cfg, day: date, root: Path | None = None, cancel_credit: str = "proportional", write=True
):
    root = Path(root or cfg.data.root_path)
    df = label_day_maker(load_replay(root, day), day_trades(root, day), cfg, day, cancel_credit)
    if write:
        write_day(
            root,
            "maker_labels" if cancel_credit == "proportional" else f"maker_labels_{cancel_credit}",
            day,
            df,
        )
    return df


def maker_summary(df: pl.DataFrame) -> pl.DataFrame:
    return (
        df.group_by("outcome")
        .agg(
            pl.len().alias("probes"),
            pl.col("filled").mean().alias("fill_rate"),
            pl.col("label").mean().alias("win_given_fill"),
            (pl.col("exit_reason") == "stop").sum().alias("stops"),
            (pl.col("exit_reason") == "cutoff").sum().alias("cutoffs"),
            *[(100 * pl.col(f"mark_{m}m")).mean().alias(f"markout_{m}m_c") for m in MARKOUTS_MIN],
        )
        .sort("outcome", descending=True)
    )

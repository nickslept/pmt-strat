"""Compact the live recorder's raw JSONL into Parquet for one ET calendar date, and check the result.

Inputs  <root>/raw/polymarket/YYYY-MM-DD/HH.jsonl, <root>/raw/alpaca/..., <root>/raw/gaps.jsonl (UTC date/hour)
Outputs <root>/parquet/<table>/<date>.parquet, tables (names configurable, see DEFAULT_TABLES):
  pm_book_live        PM_BOOK_EVENTS schema. `book` message -> event="snapshot" rows (one per level);
                      price_change -> event="change" rows (new total size at that price, 0 = level removed).
                      Plus one carried-in snapshot at 00:00 ET built from the latest `book` + changes before
                      the day (so the day file replays on its own).
  pm_rest_books       PM_BOOK_EVENTS schema, every 5-minute REST /book snapshot (event="snapshot").
  pm_trades_live      PM_TRADES schema, from last_trade_price.
  alpaca_quotes_live  ALPACA_QUOTES schema.   alpaca_trades_live  ALPACA_TRADES schema.
  gaps                GAPS schema, every recorder gap (all sources) that overlaps the day.

Live tables get their own names so they never overwrite the historical loaders' pm_book_events / pm_trades.
Deterministic: same raw input -> byte-identical files.

Check: the book rebuilt by BookReplay from pm_book_live must equal every REST snapshot. The REST response
carries the hash of the last book change, which also appears on the matching price_change entry; we compare
REST with the replayed book right after that message. Snapshots whose hash is not in the stream are compared
at the REST arrival time instead. We also compare the replayed best bid/ask with the best_bid / best_ask the
server attaches to every price_change.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import polars as pl
import pyarrow as pa

from pmedge.record import alpaca as ap
from pmedge.record import polymarket as pm
from pmedge.record.writer import iter_raw_lines
from pmedge.schemas import ALPACA_QUOTES, ALPACA_TRADES, GAPS, PM_BOOK_EVENTS, PM_TRADES, conform
from pmedge.store.book import BookReplay
from pmedge.store.io import write_day
from pmedge.timeutil import NS, et_ns

DEFAULT_TABLES = {
    "book": "pm_book_live",
    "rest": "pm_rest_books",
    "trades": "pm_trades_live",
    "quotes": "alpaca_quotes_live",
    "atrades": "alpaca_trades_live",
    "gaps": "gaps",
}
HOUR_NS = 3600 * NS


def day_bounds(d: date) -> tuple[int, int]:
    return et_ns(d, "00:00"), et_ns(d + timedelta(days=1), "00:00")


def raw_files(raw_dir: Path, source: str, start_ns: int, end_ns: int) -> list[Path]:
    """Hourly files whose UTC hour overlaps [start_ns, end_ns)."""
    out = []
    h = start_ns - start_ns % HOUR_NS
    while h < end_ns:
        dt = datetime.fromtimestamp(h // NS, tz=UTC)
        p = Path(raw_dir) / source / dt.strftime("%Y-%m-%d") / f"{dt.hour:02d}.jsonl"
        if p.exists():
            out.append(p)
        h += HOUR_NS
    return out


def read_raw(raw_dir: Path, source: str, start_ns: int, end_ns: int) -> list[dict]:
    lines = []
    for p in raw_files(raw_dir, source, start_ns, end_ns):
        lines.extend(r for r in iter_raw_lines(p) if start_ns <= int(r["ts_recv"]) < end_ns)
    lines.sort(key=lambda r: int(r["ts_recv"]))  # stable
    return lines


def read_gaps(raw_dir: Path) -> list[dict]:
    p = Path(raw_dir) / "gaps.jsonl"
    if not p.exists():
        return []
    rows = list(iter_raw_lines(p))
    rows.sort(key=lambda g: (g["source"], int(g["start_ts"]), int(g["end_ts"]), g.get("reason", "")))
    return rows


# ---------------------------------------------------------------------------------------------------
@dataclass
class PmDay:
    book: list[dict] = field(default_factory=list)
    rest: list[dict] = field(default_factory=list)
    trades: list[dict] = field(default_factory=list)
    hash_ts: dict[tuple[str, str], int] = field(default_factory=dict)  # (outcome, hash) -> ts_recv
    bba: list[tuple[int, str, float | None, float | None]] = field(default_factory=list)
    carried: dict[str, int] = field(default_factory=dict)  # outcome -> ts of the book it came from
    n_book_msgs: int = 0
    n_change_msgs: int = 0


def _level_rows(ts_exch, ts_recv, asset, outcome, event, bids, asks) -> list[dict]:
    rows = []
    for side, levels in (("bid", bids), ("ask", asks)):
        for px, sz in levels:
            rows.append(
                dict(
                    ts_exch=ts_exch,
                    ts_recv=ts_recv,
                    asset_id=asset,
                    outcome=outcome,
                    event=event,
                    side=side,
                    price=px,
                    size=sz,
                )
            )
    return rows


def build_polymarket(
    lines: list[dict], tokens: dict[str, str], day_start: int, day_end: int, gaps: list[dict]
) -> PmDay:
    """tokens: asset_id -> outcome. `lines` may start before day_start (lookback for the carried-in book)."""
    out = PmDay()
    state = {o: pm.LiveBook() for o in ("yes", "no")}
    last_book_ts = {o: 0 for o in ("yes", "no")}
    last_exch = {o: 0 for o in ("yes", "no")}
    asset_of = {o: a for a, o in tokens.items()}
    carried = False

    def carry_in() -> None:
        pm_gaps = [(int(g["start_ts"]), int(g["end_ts"])) for g in gaps if g["source"] == pm.SOURCE]
        for o in ("yes", "no"):
            st = state[o]
            if not st.trusted:
                continue
            # a recorder gap after the last book (and before the day) means the state may be wrong
            if any(s < day_start and e > last_book_ts[o] for s, e in pm_gaps):
                continue
            bids, asks = st.levels()
            out.book.extend(_level_rows(last_exch[o], day_start, asset_of[o], o, "snapshot", bids, asks))
            out.carried[o] = last_book_ts[o]

    for r in lines:
        ts = int(r["ts_recv"])
        if not carried and ts >= day_start:
            carry_in()
            carried = True
        in_day = day_start <= ts < day_end
        ch = r.get("channel")
        payload = r.get("payload", "")
        if ch == pm.CH_REST:
            if not in_day:
                continue
            try:
                b = pm.parse_book(json.loads(payload))
            except (ValueError, KeyError, TypeError):
                continue
            o = tokens.get(b.asset_id)
            if o is None:
                continue
            bids, asks = pm.levels_of(b)
            for row in _level_rows(b.ts_exch, ts, b.asset_id, o, "snapshot", bids, asks):
                row["hash"] = b.hash
                out.rest.append(row)
            continue
        if ch != pm.CH_WS:
            continue
        for m in pm.iter_items(payload):
            try:
                if pm.is_book(m):
                    b = pm.parse_book(m)
                    o = tokens.get(b.asset_id)
                    if o is None:
                        continue
                    state[o].apply_book(b, ts)
                    last_book_ts[o], last_exch[o] = ts, b.ts_exch
                    if in_day:
                        out.n_book_msgs += 1
                        bids, asks = pm.levels_of(b)
                        out.book.extend(_level_rows(b.ts_exch, ts, b.asset_id, o, "snapshot", bids, asks))
                        out.hash_ts.setdefault((o, b.hash), ts)
                elif m.get("event_type") == "price_change":
                    changes = pm.parse_changes(m)
                    if in_day:
                        out.n_change_msgs += 1
                    for c in changes:
                        o = tokens.get(c.asset_id)
                        if o is None:
                            continue
                        state[o].apply_change(c, ts)
                        last_exch[o] = c.ts_exch
                        if in_day:
                            out.book.append(
                                dict(
                                    ts_exch=c.ts_exch,
                                    ts_recv=ts,
                                    asset_id=c.asset_id,
                                    outcome=o,
                                    event="change",
                                    side=c.side,
                                    price=c.price,
                                    size=c.size,
                                )
                            )
                            out.hash_ts[(o, c.hash)] = ts
                            out.bba.append((ts, o, c.best_bid, c.best_ask))
                elif m.get("event_type") == "last_trade_price" and in_day:
                    t = pm.parse_trade(m)
                    o = tokens.get(t.asset_id)
                    if o is not None:
                        out.trades.append(
                            dict(
                                ts_exch=t.ts_exch,
                                ts_recv=ts,
                                asset_id=t.asset_id,
                                outcome=o,
                                price=t.price,
                                size=t.size,
                                taker_side=t.taker_side,
                            )
                        )
            except (KeyError, ValueError, TypeError):
                continue
    if not carried:
        carry_in()
    return out


def build_alpaca(lines: list[dict]) -> tuple[list[dict], list[dict]]:
    quotes, trades = [], []
    for r in lines:
        ts = int(r["ts_recv"])
        for m in ap.iter_msgs(r.get("payload", "")):
            try:
                if m.get("T") == "q":
                    quotes.append(ap.parse_quote(m, ts))
                elif m.get("T") == "t":
                    trades.append(ap.parse_trade(m, ts))
            except (KeyError, ValueError, TypeError):
                continue
    return quotes, trades


def _table(rows: list[dict], schema: pa.Schema) -> pa.Table:
    if not rows:
        return schema.empty_table()
    cols = {f.name: [r[f.name] for r in rows] for f in schema}
    return conform(pa.table(cols), schema)


# ---------------------------------------------------------------------------------------------------
def _levels(bids, asks) -> tuple[tuple, tuple]:
    return tuple(bids), tuple(asks)


def check_rest(book: pl.DataFrame, rest: pl.DataFrame, gaps: pl.DataFrame, hash_ts: dict) -> dict:
    """Compare the replayed stream book with every REST snapshot."""
    replay = BookReplay(book, gaps, depth=None)
    res = {"n": 0, "hash_matched": 0, "hash_equal": 0, "time_compared": 0, "time_equal": 0,
           "top_equal": 0, "no_stream_book": 0, "mismatches": []}  # fmt: skip
    if not len(rest):
        return res
    for (ts_recv, outcome, h), grp in rest.group_by(["ts_recv", "outcome", "hash"], maintain_order=True):
        res["n"] += 1
        bids = tuple(
            (p, s)
            for p, s in sorted(
                (
                    (p, s)
                    for sd, p, s in zip(grp["side"], grp["price"], grp["size"], strict=True)
                    if sd == "bid"
                ),
                key=lambda x: -x[0],
            )
        )
        asks = tuple(
            (p, s)
            for p, s in sorted(
                (
                    (p, s)
                    for sd, p, s in zip(grp["side"], grp["price"], grp["size"], strict=True)
                    if sd == "ask"
                ),
                key=lambda x: x[0],
            )
        )
        t = hash_ts.get((outcome, h))
        if t is not None:
            res["hash_matched"] += 1
            b = replay.at(t, outcome)
        else:
            res["time_compared"] += 1
            b = replay.at(int(ts_recv), outcome)
        if b is None:
            res["no_stream_book"] += 1
            continue
        equal = (b.bids, b.asks) == (bids, asks)
        top = (b.best_bid, b.best_ask, b.bid_size, b.ask_size) == (
            bids[0][0] if bids else None, asks[0][0] if asks else None,
            bids[0][1] if bids else 0.0, asks[0][1] if asks else 0.0,
        )  # fmt: skip
        res["top_equal"] += int(top)
        if t is not None:
            res["hash_equal"] += int(equal)
        else:
            res["time_equal"] += int(equal)
        if not equal and len(res["mismatches"]) < 20:
            diff = sorted(set(b.bids) ^ set(bids))[:4] + sorted(set(b.asks) ^ set(asks))[:4]
            res["mismatches"].append(
                {"ts_recv": int(ts_recv), "outcome": outcome, "by": "hash" if t is not None else "time",
                 "differing_levels": diff}
            )  # fmt: skip
    return res


def check_bba(book: pl.DataFrame, gaps: pl.DataFrame, bba: list) -> dict:
    replay = BookReplay(book, gaps, depth=None)
    n = ok = 0
    for ts, o, bb, ba in bba:
        if bb is None and ba is None:
            continue
        b = replay.at(ts, o)
        if b is None:
            continue
        n += 1
        bb = bb or None  # the server reports 0 for an empty side
        ba = ba or None
        ok += int(b.best_bid == bb and b.best_ask == ba)
    return {"n": n, "equal": ok}


# ---------------------------------------------------------------------------------------------------
def compact_day(
    root: Path,
    d: date,
    yes_token: str,
    no_token: str,
    tables: dict[str, str] | None = None,
    lookback_hours: float = 3.0,
    raw_dir: Path | None = None,
    write_report: bool = True,
) -> dict:
    tables = {**DEFAULT_TABLES, **(tables or {})}
    root = Path(root)
    raw_dir = Path(raw_dir) if raw_dir else root / "raw"
    start, end = day_bounds(d)
    tokens = {yes_token: "yes", no_token: "no"}
    gaps = read_gaps(raw_dir)

    pm_lines = read_raw(raw_dir, pm.SOURCE, start - int(lookback_hours * HOUR_NS), end)
    pmd = build_polymarket(pm_lines, tokens, start, end, gaps)
    quotes, atrades = build_alpaca(read_raw(raw_dir, ap.SOURCE, start, end))
    day_gaps = [g for g in gaps if int(g["start_ts"]) < end and int(g["end_ts"]) >= start]

    out_tables = {
        "book": _table(pmd.book, PM_BOOK_EVENTS),
        "rest": _table(pmd.rest, PM_BOOK_EVENTS),
        "trades": _table(pmd.trades, PM_TRADES),
        "quotes": _table(quotes, ALPACA_QUOTES),
        "atrades": _table(atrades, ALPACA_TRADES),
        "gaps": _table(day_gaps, GAPS),
    }
    paths = {k: write_day(root, tables[k], d, t) for k, t in out_tables.items()}

    book_df = pl.from_arrow(out_tables["book"])
    gaps_df = pl.from_arrow(out_tables["gaps"]).filter(pl.col("source") == pm.SOURCE)
    rest_df = pl.DataFrame(pmd.rest) if pmd.rest else pl.DataFrame(
        schema={"ts_recv": pl.Int64, "outcome": pl.String, "hash": pl.String, "side": pl.String,
                "price": pl.Float64, "size": pl.Float64}
    )  # fmt: skip
    summary = {
        "date": d.isoformat(),
        "rows": {tables[k]: t.num_rows for k, t in out_tables.items()},
        "book_msgs": pmd.n_book_msgs,
        "change_msgs": pmd.n_change_msgs,
        "carried_in": {o: int(ts) for o, ts in pmd.carried.items()},
        "rest_check": check_rest(book_df, rest_df, gaps_df, pmd.hash_ts),
        "bba_check": check_bba(book_df, gaps_df, pmd.bba),
        "paths": {k: str(p) for k, p in paths.items()},
    }
    if write_report:
        rp = root / "reports" / f"compact_check_{d.isoformat()}.md"
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text(render_summary(summary), encoding="utf-8")
        summary["report"] = str(rp)
    return summary


def render_summary(s: dict) -> str:
    rc, bc = s["rest_check"], s["bba_check"]
    lines = [f"# Compaction check {s['date']}", "", "## Rows written", ""]
    lines += [f"- {k}: {v}" for k, v in s["rows"].items()]
    lines += [
        "",
        f"Stream messages in the day: {s['book_msgs']} book, {s['change_msgs']} price_change. "
        f"Carried-in book at 00:00 ET: {', '.join(s['carried_in']) or 'none'}.",
        "",
        "## Rebuilt book vs REST snapshots",
        "",
        f"- REST snapshots: {rc['n']}",
        f"- matched to a stream message by hash: {rc['hash_matched']}, full book identical: {rc['hash_equal']}",
        f"- compared at REST arrival time (hash not in stream): {rc['time_compared']}, identical: {rc['time_equal']}",
        f"- top of book (price and size) identical: {rc['top_equal']} / {rc['n'] - rc['no_stream_book']}",
        f"- no stream book yet: {rc['no_stream_book']}",
        "",
        "## Rebuilt best bid/ask vs best_bid/best_ask on every price_change",
        "",
        f"- {bc['equal']} / {bc['n']} identical",
    ]
    if rc["mismatches"]:
        lines += ["", "## Mismatches (first 20)", ""]
        lines += [f"- {json.dumps(m)}" for m in rc["mismatches"]]
    return "\n".join(lines) + "\n"


def rest_ok(s: dict) -> bool:
    rc = s["rest_check"]
    return rc["hash_equal"] == rc["hash_matched"] and s["bba_check"]["equal"] == s["bba_check"]["n"]

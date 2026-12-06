"""Offline tests for the live recorder (W1/W2) and compaction (W3 compact)."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from datetime import date
from pathlib import Path

import polars as pl
import pytest

from pmedge.record import alpaca as ap
from pmedge.record import keepawake
from pmedge.record import polymarket as pm
from pmedge.record.writer import Clock, RawWriter, hour_path, iter_raw_lines, last_ts_on_disk
from pmedge.store import compact as cp
from pmedge.store.book import BookReplay
from pmedge.store.io import read_days, write_day
from pmedge.timeutil import NS, et_ns

FIX = Path(__file__).parent / "fixtures_record"
PM_SAMPLE = FIX / "pm_raw_sample.jsonl"  # real messages captured by the live check (2026-12-06 ET)
AL_SAMPLE = FIX / "alpaca_raw_sample.jsonl"  # documented v2 IEX format + real control frames
SAMPLE_DAY = date(2026, 12, 6)


@pytest.fixture
def tokens(cfg):
    return cfg.market.yes_token, cfg.market.no_token


def _lines(path: Path) -> list[dict]:
    return list(iter_raw_lines(path))


def _replay_into(raw_dir: Path, lines: list[dict]) -> None:
    w = RawWriter(raw_dir)
    for r in lines:
        w.write(r["source"], r["channel"], r["payload"], int(r["ts_recv"]))
    w.close()


# ---------------------------------------------------------------------------------------------------
# parsing
# ---------------------------------------------------------------------------------------------------
def test_polymarket_sample_parses_and_matches_rest(tokens):
    yes, no = tokens
    lines = _lines(PM_SAMPLE)
    books = {"yes": pm.LiveBook(), "no": pm.LiveBook()}
    tok = {yes: "yes", no: "no"}
    n_book = n_change = n_rest = 0
    for r in lines:
        ts = int(r["ts_recv"])
        if r["channel"] == pm.CH_REST:
            b = pm.parse_book(json.loads(r["payload"]))
            assert books[tok[b.asset_id]].levels() == pm.levels_of(b)  # stream book == REST
            n_rest += 1
            continue
        for m in pm.iter_items(r["payload"]):
            if pm.is_book(m):
                b = pm.parse_book(m)
                books[tok[b.asset_id]].apply_book(b, ts)
                n_book += 1
            elif m.get("event_type") == "price_change":
                for c in pm.parse_changes(m):
                    books[tok[c.asset_id]].apply_change(c, ts)
                    assert c.side in ("bid", "ask")
                    n_change += 1
                    if c.best_bid is not None:
                        assert books[tok[c.asset_id]].best_bid == c.best_bid
    assert n_book >= 2 and n_change > 0 and n_rest >= 2


def test_polymarket_formats():
    # initial dump: list of books without event_type; a book with event_type; legacy price_change
    dump = json.dumps([{"asset_id": "A", "timestamp": "1000", "hash": "h", "bids": [{"price": "0.4", "size": "5"}],
                        "asks": [{"price": "0.5", "size": "7"}]}])  # fmt: skip
    items = list(pm.iter_items(dump))
    assert len(items) == 1 and pm.is_book(items[0])
    b = pm.parse_book(items[0])
    assert b.ts_exch == 1000 * 1_000_000 and b.bids == [(0.4, 5.0)] and b.asks == [(0.5, 7.0)]
    assert not list(pm.iter_items("PONG")) and not list(pm.iter_items("NO NEW ASSETS"))
    legacy = {"event_type": "price_change", "asset_id": "A", "timestamp": "2000",
              "changes": [{"price": "0.45", "side": "SELL", "size": "0"}]}  # fmt: skip
    (c,) = pm.parse_changes(legacy)
    assert (c.asset_id, c.side, c.price, c.size) == ("A", "ask", 0.45, 0.0)
    t = pm.parse_trade({"event_type": "last_trade_price", "asset_id": "A", "price": "0.48", "size": "10",
                        "side": "BUY", "timestamp": "3000"})  # fmt: skip
    assert (t.price, t.size, t.taker_side, t.ts_exch) == (0.48, 10.0, "buy", 3_000_000_000)


def test_alpaca_sample_parses():
    quotes, trades = cp.build_alpaca(_lines(AL_SAMPLE))
    assert len(quotes) == 3 and len(trades) == 2
    q = quotes[0]
    assert q["symbol"] == "NVDA" and q["bid_px"] < q["ask_px"]
    assert q["ts_exch"] % 1000 == 789 % 1000  # nanosecond digits kept
    assert trades[0]["conditions"] == "@,I"
    assert (
        ap.parse_rfc3339_ns("2026-12-07T14:30:00.5Z") == et_ns(SAMPLE_DAY.replace(day=7), "09:30") + NS // 2
    )
    assert ap.parse_rfc3339_ns("2026-12-07T09:30:00-05:00") == et_ns(SAMPLE_DAY.replace(day=7), "09:30")


def test_alpaca_trade_subscription_fits_free_limit(cfg, tmp_path):
    c = ap.AlpacaClient(cfg.symbols, RawWriter(tmp_path), Clock(), key_loader=lambda: ("k", "s"))
    assert len(c.symbols) + len(c.trade_symbols) <= ap.SUBSCRIPTION_LIMIT
    assert set(cfg.named_stocks) <= set(c.trade_symbols)


# ---------------------------------------------------------------------------------------------------
# writer
# ---------------------------------------------------------------------------------------------------
def test_writer_rotates_by_utc_hour(tmp_path):
    w = RawWriter(tmp_path)
    t0 = 1796540399 * NS  # 2026-12-06 06:59:59 UTC
    w.write("polymarket", "ws_market", '{"a":1}', t0)
    w.write("polymarket", "ws_market", '{"a":2}', t0 + 2 * NS)  # 07:00:01
    w.write("alpaca", "iex", "[]", t0 + 3 * NS)
    w.flush()
    p1, p2 = hour_path(tmp_path, "polymarket", t0), hour_path(tmp_path, "polymarket", t0 + 2 * NS)
    assert p1.name == "06.jsonl" and p2.name == "07.jsonl" and p1.parent.name == "2026-12-06"
    assert [r["payload"] for r in iter_raw_lines(p1)] == ['{"a":1}']
    assert [r["payload"] for r in iter_raw_lines(p2)] == ['{"a":2}']
    w.close()
    assert last_ts_on_disk(tmp_path, "polymarket") == t0 + 2 * NS
    # a crash can leave a partial last line: it is skipped
    with open(p2, "a", encoding="utf-8") as f:
        f.write('{"ts_recv": 99, "sou')
    assert last_ts_on_disk(tmp_path, "polymarket") == t0 + 2 * NS
    assert len(list(iter_raw_lines(p2))) == 1


def test_clock_strictly_increasing():
    c = Clock()
    ts = [c.now() for _ in range(10000)]
    assert all(b > a for a, b in zip(ts, ts[1:], strict=False))


def test_keepawake_is_safe():
    keepawake.acquire()
    keepawake.release()


# ---------------------------------------------------------------------------------------------------
# gaps
# ---------------------------------------------------------------------------------------------------
def test_polymarket_gap_until_fresh_book(tmp_path, tokens):
    yes, no = tokens
    w = RawWriter(tmp_path)
    c = pm.PolymarketClient(yes, no, w, Clock())
    assert c.open_gap is None
    book = lambda a: {"asset_id": a, "timestamp": "1", "hash": "h", "bids": [{"price": "0.4", "size": "1"}],  # noqa: E731
                      "asks": [{"price": "0.5", "size": "1"}]}  # fmt: skip
    c.on_message(json.dumps([book(yes), book(no)]), 100)
    c.on_message("PONG", 150)
    assert c.books["yes"].trusted and not w.gaps_path.exists()
    c.on_disconnect(200, "disconnect:ConnectionClosedError")
    assert not c.books["yes"].trusted and c.open_gap == (150, "disconnect:ConnectionClosedError")
    c.on_message(json.dumps([book(yes)]), 300)  # only Yes so far: gap stays open
    assert c.open_gap is not None
    c.on_message(json.dumps([book(no)]), 310)
    (g,) = list(iter_raw_lines(w.gaps_path))
    assert g == {
        "source": "polymarket",
        "start_ts": 150,
        "end_ts": 310,
        "reason": "disconnect:ConnectionClosedError",
    }
    w.close()
    # a restarted recorder opens a gap from the last line on disk
    c2 = pm.PolymarketClient(yes, no, RawWriter(tmp_path), Clock())
    assert c2.open_gap == (310, "recorder_restart")


def test_alpaca_gap_until_resubscribed(tmp_path, cfg):
    w = RawWriter(tmp_path)
    c = ap.AlpacaClient(cfg.symbols, w, Clock(), key_loader=lambda: ("k", "s"))
    c.on_message('[{"T":"subscription","quotes":["NVDA"]}]', 10)
    c.on_disconnect(50, "disconnect:ConnectionClosedError")
    c.on_message('[{"T":"success","msg":"connected"}]', 80)
    c.on_message('[{"T":"subscription","quotes":["NVDA"]}]', 90)
    (g,) = list(iter_raw_lines(w.gaps_path))
    assert (g["source"], g["start_ts"], g["end_ts"]) == ("alpaca", 50, 90)


# ---------------------------------------------------------------------------------------------------
# compaction
# ---------------------------------------------------------------------------------------------------
def _digest(paths: dict) -> dict:
    return {k: hashlib.sha256(Path(p).read_bytes()).hexdigest() for k, p in paths.items()}


def test_compaction_idempotent_and_book_matches_rest(tmp_path, tokens):
    yes, no = tokens
    _replay_into(tmp_path / "raw", _lines(PM_SAMPLE) + _lines(AL_SAMPLE))
    s1 = cp.compact_day(tmp_path, SAMPLE_DAY, yes, no)
    d1 = _digest(s1["paths"])
    s2 = cp.compact_day(tmp_path, SAMPLE_DAY, yes, no)
    assert _digest(s2["paths"]) == d1  # byte-identical
    rc = s1["rest_check"]
    assert rc["n"] >= 2 and rc["hash_matched"] == rc["n"] and rc["hash_equal"] == rc["n"]
    assert cp.rest_ok(s1) and s1["bba_check"]["n"] > 0
    assert s1["rows"]["alpaca_quotes_live"] == 3

    # the output loads into BookReplay and equals the REST snapshot at its arrival
    ev = read_days(tmp_path, "pm_book_live", [SAMPLE_DAY])
    assert set(ev["event"].unique()) == {"snapshot", "change"}
    rp = BookReplay(ev)
    rest = read_days(tmp_path, "pm_rest_books", [SAMPLE_DAY])
    last = rest.filter(pl.col("ts_recv") == rest["ts_recv"].max())
    o = last["outcome"][0]
    b = rp.at(int(last["ts_recv"][0]), o)
    assert b.best_bid == last.filter(pl.col("side") == "bid")["price"].max()
    assert b.best_ask == last.filter(pl.col("side") == "ask")["price"].min()


def test_compaction_carries_book_into_next_day(tmp_path, tokens):
    yes, no = tokens
    lines = _lines(PM_SAMPLE)
    # shift so the book arrives 10 minutes before ET midnight and changes continue after it
    day_start = et_ns(date(2026, 12, 7), "00:00")
    first_change = next(int(r["ts_recv"]) for r in lines if '"price_change"' in r["payload"])
    shift = day_start - first_change - 1
    for r in lines:
        r["ts_recv"] = int(r["ts_recv"]) + shift
    _replay_into(tmp_path / "raw", lines)
    s = cp.compact_day(tmp_path, date(2026, 12, 7), yes, no, write_report=False)
    assert set(s["carried_in"]) == {"yes", "no"}
    ev = read_days(tmp_path, "pm_book_live", [date(2026, 12, 7)])
    assert (
        ev["ts_recv"].min() == day_start
        and ev.filter(pl.col("ts_recv") == day_start)["event"][0] == "snapshot"
    )
    assert cp.rest_ok(s) and s["rest_check"]["hash_equal"] == s["rest_check"]["hash_matched"] > 0

    # a polymarket gap after the last book blocks the carry-in
    with open(tmp_path / "raw" / "gaps.jsonl", "w", encoding="utf-8") as f:
        f.write(json.dumps({"source": "polymarket", "start_ts": day_start - 5, "end_ts": day_start + 5,
                            "reason": "disconnect:x"}) + "\n")  # fmt: skip
    s = cp.compact_day(tmp_path, date(2026, 12, 7), yes, no, write_report=False)
    assert s["carried_in"] == {} and s["rows"]["gaps"] == 1


# ---------------------------------------------------------------------------------------------------
# compare_live_predexon (synthetic day)
# ---------------------------------------------------------------------------------------------------
def _load_script(name: str):
    path = Path(__file__).parents[1] / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_compare_live_predexon_report(tmp_path):
    d = date(2026, 12, 7)
    t = et_ns(d, "10:00")

    def rows(ts, event, bid, ask, sz=100.0):
        return [
            dict(
                ts_exch=ts,
                ts_recv=ts,
                asset_id="Y",
                outcome="yes",
                event=event,
                side="bid",
                price=bid,
                size=sz,
            ),
            dict(
                ts_exch=ts,
                ts_recv=ts,
                asset_id="Y",
                outcome="yes",
                event=event,
                side="ask",
                price=ask,
                size=sz,
            ),
        ]

    live = rows(t - 60 * NS, "snapshot", 0.48, 0.50) + rows(t + NS, "snapshot", 0.47, 0.49)
    live += [dict(ts_exch=t + 600 * NS, ts_recv=t + 600 * NS, asset_id="Y", outcome="yes", event="change",
                  side="bid", price=0.48, size=50.0)]  # fmt: skip
    pred = rows(t + 5 * NS, "snapshot", 0.47, 0.49) + rows(t + 1800 * NS, "snapshot", 0.46, 0.50)
    trades = [dict(ts_exch=ts, ts_recv=ts, asset_id="Y", outcome="yes", price=0.49, size=10.0, taker_side="buy")
              for ts in (t, t + 1800 * NS)]  # fmt: skip
    write_day(tmp_path, "pm_book_live", d, pl.DataFrame(live))
    write_day(tmp_path, "pm_book_events", d, pl.DataFrame(pred))
    write_day(tmp_path, "pm_trades", d, pl.DataFrame(trades))
    mod = _load_script("compare_live_predexon")
    text = mod.run(tmp_path, d, "pm_book_live", None, None, 2000)
    assert "Trade events in market hours: 2" in text
    assert "best bid match: 1/2" in text  # first trade matches, second does not (live 0.48 vs Predexon 0.46)
    assert "| 10:00:00 | 10:30:00 |" in text

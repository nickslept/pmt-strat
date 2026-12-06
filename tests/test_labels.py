from __future__ import annotations

from datetime import date

import polars as pl
import pytest

from pmedge.labels.triple_barrier import build_labels, label_day, label_summary, load_replay
from pmedge.schemas import LABELS
from pmedge.store.book import BookReplay
from pmedge.store.io import read_days, write_day
from pmedge.timeutil import NS, et_ns, session_from_cfg

DAY = date(2026, 11, 18)
EARLY = date(2026, 11, 27)  # 13:00 close -> last_entry 12:30, exit 12:50


def _snaps(*snaps: tuple) -> pl.DataFrame:
    """snaps: (ts_ns, outcome, bid, ask[, bid_sz, ask_sz]) -> pm_book_events rows (one level each side)."""
    rows = []
    for s in snaps:
        ts, outcome, bid, ask = s[:4]
        bsz, asz = (s[4], s[5]) if len(s) > 4 else (100.0, 200.0)
        for side, px, sz in (("bid", bid, bsz), ("ask", ask, asz)):
            rows.append(
                {
                    "ts_exch": ts,
                    "ts_recv": ts,
                    "asset_id": outcome,
                    "outcome": outcome,
                    "event": "snapshot",
                    "side": side,
                    "price": px,
                    "size": sz,
                }
            )
    return pl.DataFrame(rows)


def _row(df: pl.DataFrame, ts: int, outcome: str = "yes") -> dict:
    sub = df.filter((pl.col("ts") == ts) & (pl.col("outcome") == outcome))
    assert len(sub) == 1
    return sub.row(0, named=True)


def _labels(cfg, day, *snaps):
    return label_day(BookReplay(_snaps(*snaps)), cfg, day)


def t(day, hm, s=0.0):
    return et_ns(day, hm) + int(s * NS)


def test_bid_hits_target_first(cfg):
    df = _labels(
        cfg,
        DAY,
        (t(DAY, "09:29"), "yes", 0.45, 0.48, 100.0, 425.0),
        (t(DAY, "10:00"), "yes", 0.53, 0.55),
        (t(DAY, "11:00"), "yes", 0.40, 0.44),
    )
    r = _row(df, t(DAY, "09:30"))
    assert (r["entry_px"], r["entry_sz"], r["target_px"], r["stop_px"]) == (0.48, 425.0, 0.53, 0.42)
    assert (r["label"], r["exit_reason"], r["exit_ts"]) == (1, "take_profit", t(DAY, "10:00"))
    assert r["book_age_s"] == 60.0


def test_stop_first(cfg):
    df = _labels(
        cfg,
        DAY,
        (t(DAY, "09:29"), "yes", 0.45, 0.48),
        (t(DAY, "10:00"), "yes", 0.42, 0.45),  # stop 0.48 - 0.06 = 0.42, touched exactly
        (t(DAY, "11:00"), "yes", 0.60, 0.62),
    )
    r = _row(df, t(DAY, "09:30"))
    assert (r["label"], r["exit_reason"], r["exit_ts"]) == (0, "stop", t(DAY, "10:00"))


def test_neither_before_exit_is_cutoff(cfg):
    sess = session_from_cfg(DAY, cfg)
    df = _labels(
        cfg,
        DAY,
        (t(DAY, "09:29"), "yes", 0.45, 0.48),
        (t(DAY, "12:00"), "yes", 0.50, 0.52),
        (t(DAY, "15:55"), "yes", 0.70, 0.72),  # after exit_time: ignored
    )
    r = _row(df, t(DAY, "09:30"))
    assert (r["label"], r["exit_reason"], r["exit_ts"]) == (0, "cutoff", sess.exit_ns)
    assert sess.exit_ns == t(DAY, "15:50")


def test_target_includes_both_fees(cfg):
    # entry 0.48, profit 0.03, rate 0.04:
    # entry fee = 0.04*0.48*0.52 = 0.009984 -> need net 0.519984 per share
    # sell at 0.52: 0.52 - 0.04*0.52*0.48 = 0.510016 (short); 0.53: 0.53 - 0.04*0.53*0.47 = 0.520036 (clears)
    assert cfg.trading.profit_per_share == 0.03 and cfg.trading.fee_rate == 0.04
    need = 0.48 + 0.04 * 0.48 * 0.52 + 0.03
    assert 0.52 - 0.04 * 0.52 * 0.48 < need <= 0.53 - 0.04 * 0.53 * 0.47
    df = _labels(cfg, DAY, (t(DAY, "09:29"), "yes", 0.45, 0.48), (t(DAY, "10:00"), "yes", 0.52, 0.54))
    r = _row(df, t(DAY, "09:30"))
    assert r["target_px"] == 0.53
    assert r["exit_reason"] == "cutoff"  # bid 0.52 clears entry + profit but not the fees


def test_exit_uses_bid_not_ask(cfg):
    df = _labels(
        cfg,
        DAY,
        (t(DAY, "09:29"), "yes", 0.45, 0.48),
        (t(DAY, "10:00"), "yes", 0.47, 0.53),  # ask at target, bid below
        (t(DAY, "10:30"), "yes", 0.44, 0.41),  # crossed ask below stop, bid above: no stop
    )
    r = _row(df, t(DAY, "09:30"))
    assert (r["label"], r["exit_reason"]) == (0, "cutoff")
    # entry is the ask: at 10:30 the entry price is the 0.41 ask, not the 0.44 bid
    assert _row(df, t(DAY, "10:30"))["entry_px"] == 0.41


def test_latency_book_used_for_entry(cfg):
    assert cfg.trading.latency_ms == 500
    df = _labels(
        cfg,
        DAY,
        (t(DAY, "09:29"), "yes", 0.45, 0.48),
        (t(DAY, "09:30", 0.2), "yes", 0.37, 0.40),  # between t and t + latency
        (t(DAY, "09:30", 0.5), "yes", 0.38, 0.41),  # exactly t + latency: included, still entry
        (t(DAY, "09:30", 0.6), "yes", 0.30, 0.33),  # after: an exit candidate, not the entry
    )
    r = _row(df, t(DAY, "09:30"))
    assert r["entry_px"] == 0.41
    assert r["book_age_s"] == pytest.approx(-0.5)
    assert (r["exit_reason"], r["exit_ts"]) == ("stop", t(DAY, "09:30", 0.6))


def test_no_book_no_row_and_last_entry(cfg):
    df = _labels(cfg, DAY, (t(DAY, "10:00", 10), "no", 0.50, 0.53))
    assert set(df["outcome"]) == {"no"}
    assert df["ts"].min() == t(DAY, "10:01")
    assert df["ts"].max() == t(DAY, "15:30")
    assert len(df) == 330  # 10:01 .. 15:30 inclusive


def test_early_close_boundaries(cfg):
    sess = session_from_cfg(EARLY, cfg)
    assert sess.last_entry_ns == t(EARLY, "12:30") and sess.exit_ns == t(EARLY, "12:50")
    df = _labels(
        cfg,
        EARLY,
        (t(EARLY, "09:00"), "yes", 0.45, 0.48),
        (t(EARLY, "12:55"), "yes", 0.60, 0.62),  # after the early exit: ignored
    )
    assert df["ts"].min() == t(EARLY, "09:30") and df["ts"].max() == t(EARLY, "12:30")
    assert len(df) == 181
    assert set(df["exit_reason"]) == {"cutoff"}
    assert set(df["exit_ts"]) == {t(EARLY, "12:50")}


def test_fixture_day(cfg, fixture_root, fixture_day, tmp_path):
    df = build_labels(cfg, fixture_day, fixture_root, write=False)
    assert df.schema == pl.from_arrow(LABELS.empty_table()).schema
    assert df["ts"].min() == t(fixture_day, "09:32")  # first book 09:31:20, none the day before
    assert df["ts"].max() == t(fixture_day, "15:30")
    # 09:32 Yes: ask 0.48 (450), target 0.53, stop 0.42; bid peaks at 0.52 -> cutoff
    r = _row(df, t(fixture_day, "09:32"))
    assert (r["entry_px"], r["entry_sz"], r["target_px"], r["stop_px"]) == (0.48, 450.0, 0.53, 0.42)
    assert (r["label"], r["exit_reason"]) == (0, "cutoff")
    assert r["book_age_s"] == 40.0
    # 11:41 No: ask 0.48, target 0.53; No bid 0.53 at 14:00:30 -> take profit
    r = _row(df, t(fixture_day, "11:41"), "no")
    assert (r["label"], r["exit_reason"], r["exit_ts"]) == (1, "take_profit", t(fixture_day, "14:00", 30))
    # 11:41 Yes: ask 0.54, stop 0.48; Yes bid 0.44 at 14:00:30 -> stop
    r = _row(df, t(fixture_day, "11:41"))
    assert (r["stop_px"], r["label"], r["exit_reason"]) == (0.48, 0, "stop")
    assert r["exit_ts"] == t(fixture_day, "14:00", 30)

    write_day(tmp_path, "labels", fixture_day, df)
    back = read_days(tmp_path, "labels", [fixture_day])
    assert back.equals(df)

    s = label_summary(df)
    assert s["outcome"].to_list() == ["no", "yes"]
    for row in s.iter_rows(named=True):
        assert row["take_profit"] + row["stop"] + row["cutoff"] == pytest.approx(1.0)
        assert row["base_rate"] == pytest.approx(row["take_profit"])


def test_load_replay_carries_previous_day(cfg, fixture_root, fixture_day):
    # 2026-11-19 has no partition of its own; the 2026-11-18 books carry into it
    r = load_replay(fixture_root, date(2026, 11, 19))
    b = r.at(t(date(2026, 11, 19), "09:30"), "yes")
    assert b is not None and b.best_ask == 0.49

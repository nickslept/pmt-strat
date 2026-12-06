from __future__ import annotations

import polars as pl

from pmedge.store.book import BookReplay
from pmedge.timeutil import NS, et_ns


def _replay(root, day):
    return BookReplay.from_days(root, [day])


def test_before_first_snapshot_is_none(fixture_root, fixture_day):
    r = _replay(fixture_root, fixture_day)
    assert r.at(et_ns(fixture_day, "09:30"), "yes") is None


def test_hand_checked_values(fixture_root, fixture_day):
    r = _replay(fixture_root, fixture_day)
    b = r.at(et_ns(fixture_day, "10:30"), "yes")
    assert (b.best_bid, b.best_ask, b.ask_size) == (0.47, 0.50, 450.0)
    assert b.age_s == 25 * 60
    n = r.at(et_ns(fixture_day, "10:30"), "no")
    assert (n.best_bid, n.best_ask) == (0.50, 0.53)
    assert n.bids[1] == (0.49, 300.0)
    exact = et_ns(fixture_day, "11:40") + 10 * NS
    assert r.at(exact, "yes").best_ask == 0.54  # inclusive at ts_recv
    assert r.at(exact - 1, "yes").best_ask == 0.50


def test_changes_and_gaps():
    ev = pl.DataFrame(
        {
            "ts_exch": [1, 1, 5, 9],
            "ts_recv": [10, 10, 20, 30],
            "asset_id": ["y"] * 4,
            "outcome": ["yes"] * 4,
            "event": ["snapshot", "snapshot", "change", "change"],
            "side": ["bid", "ask", "ask", "ask"],
            "price": [0.45, 0.48, 0.47, 0.48],
            "size": [100.0, 200.0, 50.0, 0.0],
        }
    )
    gaps = pl.DataFrame(
        {"source": ["polymarket"], "start_ts": [25], "end_ts": [28], "reason": ["disconnect"]}
    )
    r = BookReplay(ev, gaps)
    assert r.at(15, "yes").best_ask == 0.48
    assert r.at(20, "yes").asks == ((0.47, 50.0), (0.48, 200.0))
    assert r.at(30, "yes").asks == ((0.47, 50.0),)
    assert r.at(26, "yes").in_gap and not r.at(30, "yes").in_gap
    ups = list(r.iter_updates("yes", after=10, until=30))
    assert [u.ts_book for u in ups] == [20, 30]

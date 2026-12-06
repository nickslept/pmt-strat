from __future__ import annotations

import json
import math
from datetime import date

import polars as pl
import pytest

from pmedge.backtest.engine import dummy_predictions, run_backtest, save_run
from pmedge.backtest.fills import NoBidError
from pmedge.backtest.sizing import kelly_f, loss_per_share
from pmedge.schemas import EQUITY_DAILY, TRADE_LOG
from pmedge.store.book import BookReplay
from pmedge.timeutil import NS, et_ns, session_from_cfg

DAY = date(2026, 11, 18)


def T(hm: str) -> int:
    return et_ns(DAY, hm)


def f(p: float) -> float:  # taker fee per share
    return 0.04 * p * (1 - p)


def snap(ts: int, outcome: str, bids, asks) -> list[tuple]:
    rows = [(ts, ts, outcome, outcome, "snapshot", "bid", px, sz) for px, sz in bids]
    return rows + [(ts, ts, outcome, outcome, "snapshot", "ask", px, sz) for px, sz in asks]


def replay(*snaps) -> BookReplay:
    rows = [r for s in snaps for r in s]
    names = ["ts_exch", "ts_recv", "asset_id", "outcome", "event", "side", "price", "size"]
    return BookReplay(pl.DataFrame(rows, schema=names, orient="row"))


def preds(items) -> pl.DataFrame:
    """items: (ET hh:mm, outcome, p_cal)."""
    return pl.DataFrame(
        {
            "ts": [T(hm) for hm, _, _ in items],
            "outcome": [o for _, o, _ in items],
            "p_raw": [p for *_, p in items],
            "p_cal": [p for *_, p in items],
            "model_id": ["t"] * len(items),
            "fold_id": ["t"] * len(items),
        }
    )


def run(cfg, rp, items, **kw):
    return run_backtest(cfg, preds(items), "unused", [DAY], replays={DAY: rp}, **kw)


# Mirrored-ish base books at 09:00 (before the open).
Y0 = snap(T("09:00"), "yes", [(0.45, 500), (0.44, 500)], [(0.48, 100), (0.49, 500)])
N0 = snap(T("09:00"), "no", [(0.52, 100), (0.51, 500)], [(0.55, 100), (0.56, 500)])


def test_hand_checked_day(cfg):
    rp = replay(
        Y0,
        N0,
        # 10:00 Yes bid jumps to 0.53 >= target 0.53 of lot 1 -> take-profit walking 60@0.53 + 40@0.52
        snap(T("10:00"), "yes", [(0.53, 60), (0.52, 500)], [(0.55, 200), (0.56, 500)]),
        # 11:00 No bid 0.48 <= stop 0.49 of lot 2 -> stop, gap fill 30@0.48 + 70@0.45
        snap(T("11:00"), "no", [(0.48, 30), (0.45, 500)], [(0.46, 150), (0.47, 500)]),
        # 15:00 fresh books, no exits: Yes lot 3 (stop .49, target .60), No lot 4 (stop .40, target .51)
        snap(T("15:00"), "yes", [(0.52, 100), (0.51, 500)], [(0.56, 100)]),
        snap(T("15:00"), "no", [(0.44, 100), (0.43, 500)], [(0.48, 100)]),
    )
    items = [("09:30", "yes", 0.9), ("10:00", "no", 0.9), ("12:00", "yes", 0.9), ("12:00", "no", 0.9)]
    res = run(cfg, rp, items)
    tl = res.trade_log
    assert tl.schema == pl.from_arrow(TRADE_LOG.empty_table()).schema
    assert res.equity_daily.schema == pl.from_arrow(EQUITY_DAILY.empty_table()).schema
    got = {(r["lot_id"], r["exit_reason"]): r for r in tl.iter_rows(named=True)}
    assert set(got) == {(1, "take_profit"), (2, "stop"), (3, "eod_merge"), (4, "eod_merge"), (3, "eod_sell")}

    # Lot 1: Yes 100 @ 0.48 (ask-size cap), target 0.53, TP at 10:00.
    r = got[1, "take_profit"]
    assert (r["entry_px"], r["shares"], r["exit_ts"]) == (0.48, 100, T("10:00"))
    assert r["entry_fee"] == pytest.approx(0.9984)
    assert r["exit_px"] == pytest.approx(0.526)
    assert r["exit_fee"] == pytest.approx(0.9972)  # 0.04*(60*.53*.47 + 40*.52*.48)
    assert r["pnl"] == pytest.approx(2.6044)  # 52.6 - 48 - 0.9984 - 0.9972
    assert r["entry_book_age_s"] == 1800.0 and r["p_cal"] == 0.9
    # Lot 2: No 100 @ 0.55, stop 0.49, stopped at 11:00 with a gap fill.
    r = got[2, "stop"]
    assert (r["entry_px"], r["shares"]) == (0.55, 100)
    assert r["exit_px"] == pytest.approx(0.459)
    assert r["exit_fee"] == pytest.approx(0.99252)  # 0.04*(30*.48*.52 + 70*.45*.55)
    assert r["pnl"] == pytest.approx(-11.08252)  # 45.9 - 55 - 0.99 - 0.99252
    # 12:00: Yes 200 @ 0.55, No 150 @ 0.46. Close: pairs 150; sell value 140.026 < 150 -> merge.
    r = got[3, "eod_merge"]
    assert (r["shares"], r["exit_px"], r["exit_fee"]) == (150, 0.5, 0.0)
    assert r["pnl"] == pytest.approx(-8.985)  # 150*(0.5-0.55) - 150*0.0099
    r = got[4, "eod_merge"]
    assert r["shares"] == 150 and r["pnl"] == pytest.approx(4.5096)  # 150*(0.5-0.46) - 150*0.009936
    # merged pair P&L sums to $1 - both prices - both fees
    assert got[3, "eod_merge"]["pnl"] + got[4, "eod_merge"]["pnl"] == pytest.approx(
        150 * (1 - 0.55 - 0.46) - 150 * (f(0.55) + f(0.46))
    )
    # remainder: 50 Yes sold at 0.52
    r = got[3, "eod_sell"]
    assert (r["shares"], r["exit_ts"]) == (50, T("15:50"))
    assert r["exit_px"] == pytest.approx(0.52) and r["exit_fee"] == pytest.approx(0.4992)
    assert r["pnl"] == pytest.approx(-2.4942)

    eq = res.equity_daily.row(0, named=True)
    assert eq["pnl"] == pytest.approx(-15.44772)
    assert eq["equity"] == pytest.approx(1000 - 15.44772)
    assert eq["n_trades"] == 4
    # $-minutes at cost: .48*100*30 + .55*100*60 + .55*200*230 + .46*150*230, over 380 min, / bankroll
    assert eq["exposure"] == pytest.approx(45910 / 380 / 1000)

    d = res.decisions
    assert d["ts"].max() == T("15:30") and d["ts"].min() == T("09:30")
    assert len(d) == 2 * 361
    buys = d.filter(pl.col("action") == "buy").sort("lot_id")
    assert buys["cap_bound"].to_list() == ["ask_size"] * 4
    assert buys["shares"].to_list() == [100, 100, 200, 150]


def test_selling_wins_on_non_mirrored_books(cfg):
    # Books stop mirroring at the close: Yes bid .50 + No bid .54 = 1.04.
    rp = replay(
        Y0,
        N0,
        snap(T("15:50"), "yes", [(0.50, 1000)], [(0.70, 100)]),
        snap(T("15:50"), "no", [(0.54, 1000)], [(0.70, 100)]),
    )
    # 15:50 update is also an exit check: Yes bid .50 < target .53 and > stop .42; No bid .54 < .60, > .49
    res = run(cfg, rp, [("09:30", "yes", 0.9), ("09:30", "no", 0.9)])
    tl = res.trade_log
    assert tl["exit_reason"].to_list() == ["eod_sell", "eod_sell"]
    # sell value per pair: .50 + .54 - .01 - .009936 = 1.020064 > 1.00
    y = tl.filter(pl.col("outcome") == "yes").row(0, named=True)
    n = tl.filter(pl.col("outcome") == "no").row(0, named=True)
    assert y["exit_px"] == 0.50 and n["exit_px"] == 0.54
    assert y["pnl"] == pytest.approx(100 * (0.50 - 0.48) - 100 * f(0.48) - 100 * f(0.50))
    assert n["pnl"] == pytest.approx(100 * (0.54 - 0.55) - 100 * f(0.55) - 100 * f(0.54))


def test_mirrored_books_merge(cfg):
    rp = replay(
        Y0,
        N0,
        snap(T("15:50"), "yes", [(0.45, 1000)], [(0.48, 100)]),
        snap(T("15:50"), "no", [(0.52, 1000)], [(0.55, 100)]),
    )
    res = run(cfg, rp, [("09:30", "yes", 0.9), ("09:30", "no", 0.9)])
    assert res.trade_log["exit_reason"].to_list() == ["eod_merge", "eod_merge"]
    assert res.trade_log["pnl"].sum() == pytest.approx(100 * (1 - 0.48 - 0.55) - 100 * (f(0.48) + f(0.55)))


def test_unmatched_shares_walk_the_bids(cfg):
    rp = replay(
        snap(T("09:00"), "yes", [(0.45, 500)], [(0.48, 1000)]),
        snap(T("15:50"), "yes", [(0.45, 50), (0.44, 100), (0.43, 500)], [(0.48, 100)]),
    )
    cfg = cfg.with_overrides(**{"trading.max_position_per_side": 200})
    res = run(cfg, rp, [("09:30", "yes", 0.9)])
    r = res.trade_log.row(0, named=True)
    assert (r["shares"], r["exit_reason"]) == (200, "eod_sell")
    assert r["exit_px"] == pytest.approx((50 * 0.45 + 100 * 0.44 + 50 * 0.43) / 200)
    assert r["exit_fee"] == pytest.approx(50 * f(0.45) + 100 * f(0.44) + 50 * f(0.43))


def test_kelly_sizing_and_side_cap(cfg):
    rp = replay(snap(T("09:00"), "yes", [(0.45, 5000)], [(0.48, 10000)]))
    p = 0.9
    L = loss_per_share(0.48, 0.42, 0.04)
    assert L == pytest.approx(0.06 + f(0.48) + f(0.42))
    k = math.floor(0.25 * kelly_f(p, 0.03, L) * 1000 / L)
    assert k == 1988
    big = cfg.with_overrides(**{"trading.max_position_per_side": 5000})
    d = run(big, rp, [("09:30", "yes", p)]).decisions.filter(pl.col("action") == "buy").row(0, named=True)
    assert (d["shares"], d["kelly_shares"], d["cap_bound"]) == (1988, 1988, "kelly")
    # per-side cap 400: first buy 400, second minute no room left
    res = run(cfg, rp, [("09:30", "yes", p), ("09:31", "yes", p)])
    d = res.decisions.filter(pl.col("outcome") == "yes", pl.col("p_cal").is_not_null()).sort("ts")
    assert d["shares"].to_list() == [400, 0]
    assert d["cap_bound"].to_list() == ["position", "min_order"]
    assert d["skip_reason"].to_list() == [None, "min_order"]
    # p below the break-even L/(W+L) ~ 0.727 -> f* <= 0 -> no trade even above the 0.60 threshold
    d = run(cfg, rp, [("09:30", "yes", 0.7)]).decisions.filter(pl.col("p_cal").is_not_null())
    assert d["skip_reason"].to_list() == ["no_edge"]
    d = run(cfg, rp, [("09:30", "yes", 0.5)]).decisions.filter(pl.col("p_cal").is_not_null())
    assert d["skip_reason"].to_list() == ["below_threshold"]


def test_depletion_until_next_update(cfg):
    rp = replay(
        Y0,
        snap(T("09:40"), "yes", [(0.45, 5000)], [(0.48, 100), (0.49, 500)]),
    )
    items = [("09:30", "yes", 0.9), ("09:31", "yes", 0.9), ("09:40", "yes", 0.9)]
    cfg = cfg.with_overrides(**{"trading.max_position_per_side": 1000})
    tl = run(cfg, rp, items).trade_log.sort("lot_id")
    # 09:30 takes the 100 at .48; 09:31 sees the same book without them -> best ask .49 (500);
    # 09:40 new update -> .48 is back.
    assert tl["entry_px"].to_list() == [0.48, 0.49, 0.48]
    assert tl["shares"].to_list() == [100, 500, 100]


def test_fill_fraction_half(cfg):
    rp = replay(
        snap(T("09:00"), "yes", [(0.45, 500)], [(0.48, 101), (0.49, 500)]),
        snap(T("09:40"), "yes", [(0.45, 500)], [(0.48, 101), (0.49, 500)]),
    )
    cfg = cfg.with_overrides(**{"trading.fill_fraction": 0.5})
    items = [("09:30", "yes", 0.9), ("09:31", "yes", 0.9), ("09:40", "yes", 0.9)]
    res = run(cfg, rp, items)
    d = res.decisions.filter(pl.col("p_cal").is_not_null()).sort("ts")
    assert d["shares"].to_list() == [50, 0, 50]  # floor(101*0.5); same book -> nothing left; new book -> 50
    assert d["skip_reason"].to_list() == [None, "min_order", None]
    assert d["ask_cap_shares"].to_list() == [50, 0, 50]


def test_max_book_age_filter(cfg):
    rp = replay(Y0)  # book from 09:00 -> 30 min old at 09:30
    items = [("09:30", "yes", 0.9)]
    d = run(cfg, rp, items, max_book_age_s=900).decisions.filter(pl.col("p_cal").is_not_null())
    assert d["skip_reason"].to_list() == ["book_too_old"] and d["book_age_s"].to_list() == [1800.0]
    assert len(run(cfg, rp, items, max_book_age_s=None).trade_log) == 1


def test_latency_uses_later_book(cfg):
    # an update lands 0.3 s after the decision: the 500 ms latency means the fill uses it; age is negative
    rp = replay(Y0, snap(T("09:30") + 3 * NS // 10, "yes", [(0.45, 500)], [(0.50, 100)]))
    d = run(cfg, rp, [("09:30", "yes", 0.95)]).decisions.filter(pl.col("action") == "buy").row(0, named=True)
    assert d["best_ask"] == 0.50 and d["book_age_s"] == pytest.approx(-0.3)


def test_empty_bid_book_at_close_raises(cfg):
    rp = replay(Y0, snap(T("15:00"), "yes", [], [(0.60, 100)]))
    with pytest.raises(NoBidError):
        run(cfg, rp, [("09:30", "yes", 0.9)])


def test_fixture_day_invariants(cfg, fixture_root, fixture_day, tmp_path):
    days = [fixture_day]
    for ff in (1.0, 0.5):
        c = cfg.with_overrides(**{"trading.fill_fraction": ff})
        p = dummy_predictions(c, fixture_root, days, seed=3)
        res = run_backtest(c, p, fixture_root, days)
        sess = session_from_cfg(fixture_day, c)
        tl, d = res.trade_log, res.decisions
        assert len(tl) > 0
        assert tl["entry_ts"].max() <= sess.last_entry_ns
        assert tl["exit_ts"].max() <= sess.exit_ns
        # flat: every lot fully closed
        lots = tl.group_by("lot_id").agg(pl.col("shares").sum())
        buys = d.filter(pl.col("action") == "buy").select("lot_id", pl.col("shares").alias("bought"))
        assert lots.join(buys, on="lot_id").filter(pl.col("shares") != pl.col("bought")).is_empty()
        assert len(lots) == len(buys)
        # never more than fill_fraction of the shown best-ask size
        b = d.filter(pl.col("action") == "buy")
        assert (b["shares"] <= b["ask_shown"] * ff).all()
        assert res.equity_daily["pnl"][0] == pytest.approx(tl["pnl"].sum())
        assert set(tl["exit_reason"]) <= {"take_profit", "stop", "eod_merge", "eod_sell"}
    run_dir = save_run(res, c, tmp_path / "run1")
    for name in ("trade_log.parquet", "equity_daily.parquet", "decisions.parquet"):
        assert (run_dir / name).exists()
    assert json.loads((run_dir / "config.json").read_text())["trading"]["fill_fraction"] == 0.5
    assert pl.read_parquet(run_dir / "trade_log.parquet").columns == TRADE_LOG.names

from __future__ import annotations

import math

import numpy as np
import polars as pl
import pytest

from pmedge.backtest.move_engine import MoveRule, round_trip_cost, run_move_backtest, to_tick
from pmedge.labels.move import move_label_day
from pmedge.model.regression import fit_stats, linear_calibration
from pmedge.timeutil import NS
from test_backtest import DAY, N0, Y0, T, f, replay, snap


def preds(items) -> pl.DataFrame:
    """items: (ET hh:mm, predicted Yes mid move)."""
    return pl.DataFrame(
        {"ts": [T(hm) for hm, _ in items], "day": [DAY] * len(items), "pred_raw": [v for _, v in items]}
    )


def run(cfg, rp, items, **kw):
    rule = MoveRule(horizon_min=kw.pop("h", 30), shares=kw.pop("shares", 50), **kw)
    return run_move_backtest(cfg, preds(items), "unused", rule, days=[DAY], replays={DAY: rp})


LAT = 500_000_000  # latency_ms 500


def test_buy_yes_and_exit_at_horizon(cfg):
    rp = replay(Y0, N0, snap(T("09:45"), "yes", [(0.55, 100)], [(0.57, 100)]))
    res = run(cfg, rp, [("09:30", 0.10)])
    tl = res.trade_log
    assert len(tl) == 1
    r = tl.row(0, named=True)
    assert r["outcome"] == "yes" and r["entry_px"] == 0.48 and r["shares"] == 50
    assert r["exit_reason"] == "horizon" and r["exit_ts"] == T("10:00") + LAT
    assert r["pnl"] == pytest.approx(50 * (0.55 - 0.48 - f(0.48) - f(0.55)))


def test_below_cost_skips(cfg):
    rp = replay(Y0, N0)
    c = round_trip_cost(rp.at(T("09:30") + LAT, "yes"), 0.04)
    assert c == pytest.approx(0.03 + f(0.48) + f(0.45))
    res = run(cfg, rp, [("09:30", c - 0.001)])
    assert len(res.trade_log) == 0
    assert res.decisions["action"][0] == "skip"
    res = run(cfg, rp, [("09:30", 0.06)], margin=0.02)  # edge 0.06 - c < 2c
    assert len(res.trade_log) == 0


def test_down_move_buys_no_and_stop(cfg):
    # No ask 0.55; stop at 0.49. At 09:40 the No bid drops to 0.48 -> stop.
    rp = replay(Y0, N0, snap(T("09:40"), "no", [(0.48, 100)], [(0.50, 100)]))
    res = run(cfg, rp, [("09:30", -0.10)])
    r = res.trade_log.row(0, named=True)
    assert r["outcome"] == "no" and r["entry_px"] == 0.55
    assert r["exit_reason"] == "stop" and r["exit_ts"] == T("09:40")


def test_horizon_past_exit_goes_to_eod(cfg):
    rp = replay(Y0, N0)
    res = run(cfg, rp, [("15:30", 0.10)], h=60)
    assert res.trade_log["exit_reason"].to_list() == ["eod_sell"]


def test_position_cap(cfg):
    cfg = cfg.with_overrides(**{"trading.max_position_per_side": 80})
    rp = replay(Y0, N0)
    res = run(cfg, rp, [("09:30", 0.10), ("09:31", 0.10), ("09:32", 0.10)])
    assert res.trade_log.group_by("lot_id").agg(pl.col("shares").sum())["shares"].sum() == 80


def test_move_labels():
    from pmedge.config import load_settings

    cfg = load_settings()
    rp = replay(Y0, N0, snap(T("09:45"), "yes", [(0.55, 100)], [(0.57, 100)]))
    df = move_label_day(rp, cfg, DAY, horizons=(15, 30))
    first = df.row(0, named=True)
    assert first["ts"] == T("09:30")
    assert first["mid"] == pytest.approx(0.465)
    assert first["move_15m"] == pytest.approx(0.56 - 0.465)  # book at 09:45 is in force at 09:45
    last = df.filter(pl.col("ts") == T("15:30")).row(0, named=True)
    assert last["move_30m"] == 0.0  # horizon cut at 15:50


def test_fit_stats_and_calibration():
    y = np.array([0.0, 0.01, -0.01, 0.02, 0.0])
    s = fit_stats(y, y)
    assert s["corr"] == pytest.approx(1.0) and s["r2_vs_zero"] == pytest.approx(1.0) and s["sign_hit"] == 1.0
    z = fit_stats(np.zeros(5), y)
    assert z["r2_vs_zero"] == 0.0 and math.isnan(z["corr"])
    a, b = linear_calibration(np.linspace(-1, 1, 20), 0.5 * np.linspace(-1, 1, 20))
    assert a == pytest.approx(0.0, abs=1e-12) and b == pytest.approx(0.5)


def test_to_tick():
    assert to_tick(0.4239, 0.001) == 0.424
    assert to_tick(0.42 - 0.06, 0.01) == 0.36
    assert NS == 1_000_000_000

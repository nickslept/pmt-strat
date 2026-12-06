from __future__ import annotations

import math
import shutil
from datetime import date, timedelta

import numpy as np
import polars as pl
import pytest

from pmedge.features.build import build_features, missing_inputs
from pmedge.store.io import read_days, reference_path, table_path, write_day
from pmedge.timeutil import NS, et_ns


def _copy_root(src, dst):
    shutil.copytree(src, dst)
    return dst


def _mid(mids: pl.DataFrame, sym: str, ts: int) -> float:
    return mids.filter((pl.col("symbol") == sym) & (pl.col("ts") == ts))["mid"].item()


def _row(df: pl.DataFrame, ts: int) -> dict:
    return df.filter(pl.col("ts") == ts).row(0, named=True)


@pytest.fixture
def feats(cfg, fixture_root, fixture_day):
    return build_features(cfg, fixture_day, fixture_root)


def test_schema_and_grid(feats, fixture_day):
    assert feats.columns[0] == "ts" and feats.columns[-1] == "is_valid"
    assert feats["ts"].dtype == pl.Int64 and feats["is_valid"].dtype == pl.Boolean
    assert all(feats[c].dtype == pl.Float64 for c in feats.columns[1:-1])
    assert feats["ts"][0] == et_ns(fixture_day, "09:30")
    assert feats["ts"][-1] == et_ns(fixture_day, "15:50")
    assert len(feats) == 381
    assert np.all(np.diff(feats["ts"].to_numpy()) == 60 * NS)
    # first yes book arrives 09:31:20 -> invalid until 09:32
    assert feats["is_valid"].to_list()[:3] == [False, False, True]


def test_no_nan_on_valid_rows(feats):
    v = feats.filter(pl.col("is_valid"))
    assert len(v) > 300
    for c in v.columns[1:-1]:
        assert not v[c].is_nan().any(), c
        assert not v[c].is_null().any(), c
        assert np.isfinite(v[c].to_numpy()).all(), c


def test_hand_calculated(feats, cfg, fixture_root, fixture_day):
    mids = read_days(fixture_root, "alpaca_mid_1m", [fixture_day])
    daily = pl.read_parquet(reference_path(fixture_root, "daily_bars"))
    d = fixture_day

    # 10:00 -- NVDA returns, minutes since open
    t = et_ns(d, "10:00")
    r = _row(feats, t)
    assert r["ret_5m_NVDA"] == pytest.approx(
        math.log(_mid(mids, "NVDA", t) / _mid(mids, "NVDA", t - 5 * 60 * NS))
    )
    assert r["ret_open_NVDA"] == pytest.approx(
        math.log(_mid(mids, "NVDA", t) / _mid(mids, "NVDA", et_ns(d, "09:30")))
    )
    prev_close = daily.filter((pl.col("symbol") == "NVDA") & (pl.col("date") == date(2026, 11, 17)))[
        "close"
    ].item()
    assert r["ret_prevclose_NVDA"] == pytest.approx(math.log(_mid(mids, "NVDA", t) / prev_close))
    assert r["minutes_since_open"] == 30.0
    assert r["minutes_to_close"] == 360.0
    assert r["day_of_week"] == 2.0  # Wednesday

    # 10:30 -- book 10:05:00 (yes 0.47 / 0.50), basket, vol, threshold distance
    t = et_ns(d, "10:30")
    r = _row(feats, t)
    assert r["pm_yes_bid"] == 0.47 and r["pm_yes_ask"] == 0.50
    assert r["pm_yes_spread"] == pytest.approx(0.03)
    assert r["pm_book_age_s"] == 25 * 60
    assert r["pm_yes_bid_sz"] == 425.0 and r["pm_yes_ask_sz"] == 450.0
    assert r["pm_no_bid_sz"] == 450.0 and r["pm_no_ask_sz"] == 425.0
    assert r["pm_yes_imbalance"] == pytest.approx((425 - 450) / 875)
    assert r["pm_yes_depth_bid_5c"] == 1725.0 and r["pm_yes_depth_ask_5c"] == 1750.0
    assert r["pm_yes_mid_chg_prev"] == pytest.approx(0.485 - 0.465)
    assert r["pm_n_updates_today"] == 2
    assert r["minutes_since_open"] == 60.0
    b1 = [math.log(_mid(mids, s, t) / _mid(mids, s, t - 60 * NS)) for s in cfg.named_stocks]
    assert r["basket_ret_1m"] == pytest.approx(np.mean(b1))
    sq = [
        math.log(_mid(mids, "NVDA", t - k * 60 * NS) / _mid(mids, "NVDA", t - (k + 1) * 60 * NS)) ** 2
        for k in range(5)
    ]
    assert r["rvol_5m_NVDA"] == pytest.approx(math.sqrt(sum(sq)))
    ath = daily.filter((pl.col("symbol") == "NVDA") & (pl.col("date") < d))["close"].max()
    assert r["thr_dist_NVDA"] == pytest.approx(math.log(_mid(mids, "NVDA", t) / (ath * 0.5)))
    soxx_qqq = math.log(_mid(mids, "SOXX", t) / _mid(mids, "SOXX", t - 1800 * NS)) - math.log(
        _mid(mids, "QQQ", t) / _mid(mids, "QQQ", t - 1800 * NS)
    )
    assert r["soxx_qqq_ret_30m"] == pytest.approx(soxx_qqq)
    assert r["has_ant"] == 1.0

    # 13:20 -- book 13:15:00 (yes 0.50 / 0.53)
    r = _row(feats, et_ns(d, "13:20"))
    assert r["pm_yes_spread"] == pytest.approx(0.03)
    assert r["pm_book_age_s"] == 300.0
    assert r["pm_yes_mid_chg_prev"] == pytest.approx(0.515 - 0.53)
    assert r["pm_yes_mid_chg_open"] == pytest.approx(0.515 - 0.465)  # no book at 09:30: first book stands in
    assert r["pm_n_updates_today"] == 4


def test_no_peeking(cfg, fixture_root, fixture_day, tmp_path):
    base = build_features(cfg, fixture_day, fixture_root)
    root = _copy_root(fixture_root, tmp_path / "data")
    T = et_ns(fixture_day, "12:00")
    rng = np.random.default_rng(1)

    mids = read_days(root, "alpaca_mid_1m", [fixture_day])
    noise = np.exp(rng.normal(0, 0.05, len(mids)))
    mids = mids.with_columns(
        pl.when(pl.col("ts") > T).then(pl.col("mid") * noise).otherwise(pl.col("mid")).alias("mid")
    )
    extra = mids.filter(pl.col("ts") > T).with_columns(pl.col("ts") + 30 * NS, pl.col("mid") * 3)
    write_day(root, "alpaca_mid_1m", fixture_day, pl.concat([mids, extra]).sort("ts"))

    ev = read_days(root, "pm_book_events", [fixture_day])
    fake = []
    for k in range(1, 6):
        ts = T + k * 600 * NS + 7
        for outcome, tok in (("yes", cfg.market.yes_token), ("no", cfg.market.no_token)):
            fake.append((ts, ts, tok, outcome, "snapshot", "bid", 0.1 * k, 10.0 * k))
            fake.append((ts, ts, tok, outcome, "snapshot", "ask", 0.1 * k + 0.05, 99.0))
    fake_df = pl.DataFrame(fake, schema=ev.columns, orient="row")
    write_day(root, "pm_book_events", fixture_day, pl.concat([ev, fake_df]))
    # a daily bar for the day itself must not leak into ATH / prev close
    p = reference_path(root, "daily_bars")
    daily = pl.read_parquet(p)
    today = daily.filter(pl.col("date") == daily["date"].max()).with_columns(
        pl.lit(fixture_day).alias("date"), pl.col("close") * 10
    )
    pl.concat([daily, today]).write_parquet(p)

    after = build_features(cfg, fixture_day, root)
    assert after.columns == base.columns
    a = after.filter(pl.col("ts") <= T)
    b = base.filter(pl.col("ts") <= T)
    assert len(a) == len(b) > 100
    for c in b.columns:
        assert a[c].equals(b[c]), c
    assert not after.filter(pl.col("ts") > T).equals(base.filter(pl.col("ts") > T))


def _shift_fixture(src_root, dst_root, src_day, dst_day):
    shift = (dst_day - src_day).days * 86400 * NS
    for table, cols in (("alpaca_mid_1m", ["ts", "quote_ts"]), ("pm_book_events", ["ts_exch", "ts_recv"])):
        df = pl.read_parquet(table_path(src_root, table, src_day))
        write_day(dst_root, table, dst_day, df.with_columns(pl.col(c) + shift for c in cols))
    ref = reference_path(dst_root, "daily_bars")
    ref.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(reference_path(src_root, "daily_bars"), ref)


def test_early_close_day(cfg, fixture_root, fixture_day, tmp_path):
    day = date(2026, 11, 27)  # 13:00 close; exit 12:50
    root = tmp_path / "data"
    _shift_fixture(fixture_root, root, fixture_day, day)
    assert missing_inputs(root, day) == []
    df = build_features(cfg, day, root)
    assert df["ts"][0] == et_ns(day, "09:30")
    assert df["ts"][-1] == et_ns(day, "12:50")
    assert len(df) == 201
    last = df.row(-1, named=True)
    assert last["minutes_to_close"] == 10.0
    assert last["day_of_week"] == 4.0
    assert df["is_valid"].sum() == 199


def test_book_carries_over_from_previous_day(cfg, fixture_root, fixture_day, tmp_path):
    root = tmp_path / "data"
    _shift_fixture(fixture_root, root, fixture_day, fixture_day)
    nxt = fixture_day + timedelta(days=1)
    _shift_fixture(fixture_root, root, fixture_day, nxt)
    df = build_features(cfg, nxt, root)
    r = df.row(0, named=True)  # 09:30: the 15:45:05 book from the day before
    assert r["is_valid"]
    assert r["pm_yes_bid"] == 0.46
    assert r["pm_n_updates_today"] == 0
    assert r["pm_book_age_s"] == pytest.approx(
        (et_ns(nxt, "09:30") - et_ns(fixture_day, "15:45") - 5 * NS) / NS
    )


def test_missing_inputs(tmp_path, fixture_day):
    assert set(missing_inputs(tmp_path, fixture_day)) == {"alpaca_mid_1m", "pm_book_events", "daily_bars"}

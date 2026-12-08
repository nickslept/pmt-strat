"""Offline tests for the historical loaders: response parsing, minute downsampling, ET date bucketing."""

from __future__ import annotations

import importlib.util
from datetime import UTC, date, datetime
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from pmedge.data import alpaca_hist, http, pm_trades
from pmedge.schemas import ALPACA_DAILY, ALPACA_MID_1M, PM_TRADES, conform
from pmedge.timeutil import MIN_NS, NS, et_date, et_ns

YES = "54930692724987225021792924039023958542270805785463374293701614625470107640058"
NO = "71936550841475053029940117015615180678146539642252616248912784448487992809353"
COND = "0x4e6916e7df7f81a6ffe55e512bc97942280f451ff133561f900f404177c52d89"

# Recorded shapes (trimmed, wallet/user fields removed).

PM_TRADES_PAGE = {
    "data": [
        {
            "side": "SELL",
            "token_id": NO,
            "condition_id": COND,
            "size": 230.31,
            "price": 0.52,
            "timestamp": 1796535804,
            "outcome": "No",
            "outcome_index": 1,
            "transaction_hash": "0xaa",
        },
        {
            "side": "BUY",
            "token_id": YES,
            "condition_id": COND,
            "size": 10.0,
            "price": 0.46,
            "timestamp": 1796498414,
            "outcome": "Yes",
            "outcome_index": 0,
            "transaction_hash": "0xbb",
        },
    ],
    "pagination": {"limit": 1000, "offset": 0, "has_more": False, "next_cursor": None},
}

ALPACA_QUOTES_PAGE = {
    "quotes": [
        {"ap": 142, "as": 1200, "ax": "V", "bp": 141.51, "bs": 100, "bx": "V", "c": ["R"],
         "t": "2026-11-20T15:00:00.067347486Z", "z": "C"},
        {"ap": 141.6, "as": 100, "ax": "V", "bp": 141.55, "bs": 100, "bx": "V", "c": ["R"],
         "t": "2026-11-20T15:00:30Z", "z": "C"},
    ],
    "symbol": "NVDA",
    "next_page_token": None,
}  # fmt: skip

ALPACA_BARS_PAGE = {
    "bars": {
        "NVDA": [
            {
                "c": 239.24,
                "h": 241.0,
                "l": 230.0,
                "n": 1,
                "o": 231.0,
                "t": "2026-10-06T04:00:00Z",
                "v": 1e8,
                "vw": 1,
            },
            {
                "c": 200.0,
                "h": 210.0,
                "l": 199.0,
                "n": 1,
                "o": 209.0,
                "t": "2026-11-20T05:00:00Z",
                "v": 2e8,
                "vw": 1,
            },
        ],
        "QQQ": [
            {"c": 700.0, "h": 701, "l": 690, "n": 1, "o": 695, "t": "2026-11-20T05:00:00Z", "v": 1e7, "vw": 1}
        ],
    },
    "next_page_token": None,
}


class FakeResp:
    def __init__(self, status: int, payload: dict | None = None, headers: dict | None = None):
        self.status_code = status
        self._payload = payload or {}
        self.headers = headers or {}

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, params=None, headers=None):
        self.calls.append((url, dict(params or {}), headers))
        return self.responses.pop(0)


# ---------------------------------------------------------------- HTTP helper


def test_get_json_retries_on_429():
    client = FakeClient([FakeResp(429, headers={"retry-after": "0"}), FakeResp(200, {"ok": 1})])
    sleeps = []
    assert http.get_json(client, "https://x", {"a": 1}, sleep=sleeps.append) == {"ok": 1}
    assert len(sleeps) == 1 and len(client.calls) == 2


# ---------------------------------------------------------------- Polymarket trades


def test_parse_trades():
    df = pm_trades.parse_trades(PM_TRADES_PAGE["data"] * 2, YES, NO)  # duplicates dropped
    assert len(df) == 2
    first = df.row(0, named=True)
    assert first["outcome"] == "yes" and first["taker_side"] == "buy" and first["asset_id"] == YES
    assert first["ts_exch"] == 1796498414 * NS
    second = df.row(1, named=True)
    assert second["outcome"] == "no" and second["taker_side"] == "sell" and second["price"] == 0.52
    by_day = pm_trades.split_by_date(df)
    for part in by_day.values():
        conform(part.to_arrow(), PM_TRADES)


def _utc(y, mo, d, h, mi=0) -> int:
    return int(datetime(y, mo, d, h, mi, tzinfo=UTC).timestamp())


def test_trades_et_bucketing_across_dst():
    # Nov 1, 2026: clocks fall back at 02:00 EDT (06:00 UTC); ET midnight is 04:00 UTC before, 05:00 UTC after.
    cases = {
        _utc(2026, 11, 1, 3, 59): date(2026, 10, 31),  # Oct 31 23:59 EDT
        _utc(2026, 11, 1, 4, 0): date(2026, 11, 1),  # Nov 1 00:00 EDT
        _utc(2026, 11, 1, 5, 30): date(2026, 11, 1),  # first 01:30 (EDT)
        _utc(2026, 11, 1, 6, 30): date(2026, 11, 1),  # second 01:30 (EST)
        _utc(2026, 11, 2, 4, 30): date(2026, 11, 1),  # Nov 1 23:30 EST
        _utc(2026, 11, 2, 5, 0): date(2026, 11, 2),  # Nov 2 00:00 EST
    }
    recs = [{**PM_TRADES_PAGE["data"][1], "timestamp": ts, "transaction_hash": str(ts)} for ts in cases]
    df = pm_trades.parse_trades(recs, YES, NO)
    got = dict(zip((df["ts_exch"] // NS).to_list(), df["et_date"].to_list(), strict=True))
    assert got == cases
    for ts, d in cases.items():
        assert et_date(ts * NS) == d
    assert sorted(pm_trades.split_by_date(df)) == [date(2026, 10, 31), date(2026, 11, 1), date(2026, 11, 2)]


# ---------------------------------------------------------------- Alpaca


def test_parse_ts_ns():
    assert alpaca_hist.parse_ts_ns("2026-11-20T15:00:00.067347486Z") == 1795186800 * NS + 67347486
    assert alpaca_hist.parse_ts_ns("2026-11-20T15:00:00Z") == 1795186800 * NS
    assert alpaca_hist.parse_ts_ns("2026-11-20T15:00:00.5Z") == 1795186800 * NS + 500_000_000
    ns = 1795186800 * NS + 123
    assert alpaca_hist.parse_ts_ns(alpaca_hist.rfc3339(ns)) == ns


def test_downsample_last_valid_quote():
    m = MIN_NS
    grid = np.array([10 * m, 11 * m, 12 * m, 13 * m], dtype=np.int64)
    t = np.array([9 * m, 10 * m, 10 * m + 5, 11 * m - 1, 11 * m + 1, 12 * m - 10], dtype=np.int64)
    bid = np.array([1.0, 2.0, 0.0, 3.0, 4.0, 5.5], dtype=np.float64)
    ask = np.array([1.1, 2.2, 3.0, 3.1, 4.4, 5.0], dtype=np.float64)  # idx2 zero bid, idx5 crossed
    df = alpaca_hist.downsample(grid, t, bid, ask, "NVDA")
    conform(df.to_arrow(), ALPACA_MID_1M)
    rows = {r["ts"]: r for r in df.iter_rows(named=True)}
    assert rows[10 * m]["quote_ts"] == 10 * m and rows[10 * m]["mid"] == pytest.approx(
        2.1
    )  # quote at ts counts
    assert rows[11 * m]["quote_ts"] == 11 * m - 1 and rows[11 * m]["bid_px"] == 3.0
    assert rows[12 * m]["quote_ts"] == 11 * m + 1  # crossed quote at 12m-10 dropped
    assert rows[13 * m]["mid"] == pytest.approx(4.2)


def test_sampler_chunks_and_points():
    m = MIN_NS
    grid = np.array([10 * m, 11 * m, 12 * m], dtype=np.int64)
    s = alpaca_hist.MinuteSampler(grid)
    s.update(*alpaca_hist.quotes_to_arrays([{"t": "1970-01-01T00:09:30Z", "bp": 1, "ap": 2}]))
    s.update(*alpaca_hist.quotes_to_arrays([{"t": "1970-01-01T00:10:30Z", "bp": 3, "ap": 4}]))
    assert list(s.qts) == [9 * m + 30 * NS, 10 * m + 30 * NS, 10 * m + 30 * NS]
    s.set_point(2, 11 * m + 59 * NS, 5.0, 6.0)
    s.set_point(1, 10 * m, 9.0, 9.0)  # older than what we have: ignored
    s.set_point(0, 11 * m, 9.0, 9.0)  # after the grid point: ignored
    df = s.frame("X")
    assert df["mid"].to_list() == [1.5, 3.5, 5.5]
    empty = alpaca_hist.MinuteSampler(grid)
    assert list(empty.missing()) == [0, 1, 2] and empty.frame("X").is_empty()


def test_session_grid_early_close():
    g = alpaca_hist.session_grid(date(2026, 11, 27))
    assert len(g) == 211 and g[-1] == et_ns(date(2026, 11, 27), "13:00")
    g = alpaca_hist.session_grid(date(2026, 11, 2))  # first EST day
    assert (
        len(g) == 391
        and int(g[0]) == et_ns(date(2026, 11, 2), "09:30") == (1793595600 + 9 * 3600 + 1800) * NS
    )


def test_mid_1m_for_day_with_fake_client():
    d = date(2026, 11, 27)  # early close, 211 minutes
    grid = alpaca_hist.session_grid(d)

    class Client:
        def __init__(self):
            self.calls = []

        def get(self, url, params=None, headers=None):
            self.calls.append((url, params))
            end = alpaca_hist.parse_ts_ns(params["end"])
            if url.endswith("/stocks/quotes"):  # window pass: AAA always quotes 1 s before, BBB never
                q = {"t": alpaca_hist.rfc3339(end - NS), "bp": 10.0, "ap": 10.2}
                return FakeResp(200, {"quotes": {"AAA": [q]}, "next_page_token": None})
            if params.get("sort") == "asc":  # stream pass for BBB: one quote at 09:29, one at 11:00:30
                qs = [
                    {"t": alpaca_hist.rfc3339(et_ns(d, "09:29")), "bp": 5.0, "ap": 5.2},
                    {"t": alpaca_hist.rfc3339(et_ns(d, "11:00") + 30 * NS), "bp": 6.0, "ap": 6.2},
                ]
                return FakeResp(200, {"quotes": qs, "next_page_token": None})
            raise AssertionError(f"unexpected call {url} {params}")

    c = Client()
    df, st = alpaca_hist.mid_1m_for_day(c, None, d, ["AAA", "BBB"], workers=2)
    conform(df.to_arrow(), ALPACA_MID_1M)
    assert st["streamed"] == ["BBB"] and st["point_calls"] == 0
    a = df.filter(pl.col("symbol") == "AAA")
    b = df.filter(pl.col("symbol") == "BBB")
    assert len(a) == len(b) == len(grid) == 211
    assert ((a["ts"] - a["quote_ts"]) == NS).all()
    at_1101 = b.filter(pl.col("ts") == et_ns(d, "11:01")).row(0, named=True)
    assert at_1101["mid"] == pytest.approx(6.1)
    at_1100 = b.filter(pl.col("ts") == et_ns(d, "11:00")).row(0, named=True)
    assert at_1100["mid"] == pytest.approx(5.1) and at_1100["quote_ts"] == et_ns(d, "09:29")


def test_daily_bars_and_ath():
    rows = [alpaca_hist.bar_row(s, b) for s, bars in ALPACA_BARS_PAGE["bars"].items() for b in bars]
    bars = pl.DataFrame(rows)
    conform(bars.to_arrow(), ALPACA_DAILY)
    assert bars["date"].to_list() == [date(2026, 10, 6), date(2026, 11, 20), date(2026, 11, 20)]
    ath = alpaca_hist.ath_table(bars, ["NVDA", "QQQ", "ANT"], {"NVDA": 0.5})
    r = {x["symbol"]: x for x in ath.iter_rows(named=True)}
    assert r["NVDA"]["ath_close"] == 239.24 and r["NVDA"]["ath_date"] == date(2026, 10, 6)
    assert r["NVDA"]["threshold_price"] == pytest.approx(119.62)
    assert r["QQQ"]["threshold_drop"] is None and r["QQQ"]["threshold_price"] is None
    assert r["ANT"]["ath_close"] is None


# ---------------------------------------------------------------- coverage helpers


def _load_script(name: str):
    p = Path(__file__).resolve().parents[1] / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_coverage_helpers():
    cov = _load_script("check_coverage")
    snaps = np.array([100, 200, 300], dtype=np.int64) * NS
    trades = np.array([98, 260, 1000], dtype=np.int64) * NS
    assert list(cov.nearest_gaps(trades, snaps)) == [2.0, 40.0, -700.0]
    ages = cov.book_ages(np.array([50, 100, 250], dtype=np.int64) * NS, snaps)
    assert np.isnan(ages[0]) and list(ages[1:]) == [0.0, 50.0]

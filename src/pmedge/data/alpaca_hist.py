"""Alpaca historical IEX quotes -> alpaca_mid_1m, and split-adjusted daily bars -> daily_bars / ath.csv.

Endpoints (REST, headers APCA-API-KEY-ID / APCA-API-SECRET-KEY, free plan 200 calls/minute):
  GET https://data.alpaca.markets/v2/stocks/quotes?symbols=A,B&start&end&feed=iex&limit=10000[&page_token]
  GET https://data.alpaca.markets/v2/stocks/{symbol}/quotes?start&end&feed=iex&limit&sort=asc|desc[&page_token]
  GET https://data.alpaca.markets/v2/stocks/bars?symbols&timeframe=1Day&adjustment=split&feed=sip&start&end

alpaca_mid_1m: for each minute ts on the session grid (09:30..close ET), the last valid IEX quote with
quote time <= ts (crossed or zero quotes dropped first). The full IEX quote stream is far too large to pull
(SPY alone is several million quotes a day), so each day is sampled in three passes:
  1. one multi-symbol request per grid minute for the window (ts - WINDOW_S, ts];
  2. symbols still missing many minutes (sparse on IEX) are streamed for the whole day [09:25, close] and
     downsampled in memory, page by page (cheap, because they are sparse);
  3. any minute still missing gets a single-symbol request sorted desc ending at ts.
All three give the same answer: the last valid quote at or before ts.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache

import httpx
import numpy as np
import polars as pl

from pmedge.data.predexon import RateLimiter, get_json
from pmedge.schemas import ALPACA_DAILY, ALPACA_MID_1M
from pmedge.timeutil import NS, et_ns, minute_grid, session_times

log = logging.getLogger(__name__)

DATA_URL = "https://data.alpaca.markets/v2/stocks"
WINDOW_S = 2  # pass-1 window before each grid minute
STREAM_IF_MISSING = 30  # pass-2 threshold: stream the symbol-day if more minutes than this are missing
PREFETCH_START = "09:25"
FALLBACK_LOOKBACK_S = 20 * 3600  # pass-3: how far back a single-symbol desc query looks
CALLS_PER_MIN = 185  # stay under the 200/minute free-plan limit


def make_client(api_key: str, secret_key: str) -> httpx.Client:
    return httpx.Client(
        headers={"APCA-API-KEY-ID": api_key, "APCA-API-SECRET-KEY": secret_key},
        timeout=httpx.Timeout(60.0),
        limits=httpx.Limits(max_connections=16, max_keepalive_connections=16),
    )


def make_limiter(calls_per_min: float = CALLS_PER_MIN) -> RateLimiter:
    return RateLimiter(60.0 / calls_per_min)


# ---------------------------------------------------------------- timestamps


@lru_cache(maxsize=1 << 16)
def _base_ns(base: str) -> int:
    return int(datetime.fromisoformat(base).replace(tzinfo=UTC).timestamp()) * NS


def parse_ts_ns(s: str) -> int:
    """RFC3339 'YYYY-MM-DDTHH:MM:SS[.fffffffff]Z' (UTC) -> int ns, keeping nanoseconds."""
    base = s[:19]
    rest = s[19:]
    frac = 0
    if rest.startswith("."):
        digits = rest[1:].rstrip("Z")
        for i, ch in enumerate(digits):
            if not ch.isdigit():
                digits = digits[:i]
                break
        frac = int((digits + "000000000")[:9])
    elif rest not in ("", "Z"):
        raise ValueError(f"unsupported timestamp {s!r} (expected UTC 'Z')")
    return _base_ns(base) + frac


def rfc3339(ns: int) -> str:
    sec, frac = divmod(ns, NS)
    return datetime.fromtimestamp(sec, tz=UTC).strftime("%Y-%m-%dT%H:%M:%S") + f".{frac:09d}Z"


# ---------------------------------------------------------------- downsampling (pure)


def quotes_to_arrays(quotes: Iterable[dict]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    qs = list(quotes)
    t = np.fromiter((parse_ts_ns(q["t"]) for q in qs), dtype=np.int64, count=len(qs))
    bid = np.fromiter((float(q.get("bp") or 0.0) for q in qs), dtype=np.float64, count=len(qs))
    ask = np.fromiter((float(q.get("ap") or 0.0) for q in qs), dtype=np.float64, count=len(qs))
    return t, bid, ask


def valid_mask(bid: np.ndarray, ask: np.ndarray) -> np.ndarray:
    """Drop zero and crossed quotes: keep bid > 0, ask > 0, ask >= bid."""
    return (bid > 0) & (ask > 0) & (ask >= bid)


class MinuteSampler:
    """Last valid quote at or before each grid ts, fed with time-ascending chunks of quotes."""

    def __init__(self, grid: np.ndarray):
        self.grid = np.asarray(grid, dtype=np.int64)
        n = len(self.grid)
        self.qts = np.full(n, -1, dtype=np.int64)
        self.bid = np.full(n, np.nan)
        self.ask = np.full(n, np.nan)

    def update(self, t: np.ndarray, bid: np.ndarray, ask: np.ndarray) -> None:
        """Chunk must be sorted by t; quotes in later updates are assumed not older than earlier ones,
        but to be safe a grid point is only overwritten by a later quote."""
        m = valid_mask(bid, ask)
        if not m.any():
            return
        t, bid, ask = t[m], bid[m], ask[m]
        order = np.argsort(t, kind="stable")
        t, bid, ask = t[order], bid[order], ask[order]
        idx = np.searchsorted(t, self.grid, side="right") - 1
        has = idx >= 0
        cand = np.where(has, t[np.clip(idx, 0, None)], -1)
        better = has & (cand >= self.qts)
        self.qts[better] = cand[better]
        self.bid[better] = bid[idx[better]]
        self.ask[better] = ask[idx[better]]

    def set_point(self, i: int, ts: int, bid: float, ask: float) -> None:
        if ts <= self.grid[i] and ts >= self.qts[i]:
            self.qts[i], self.bid[i], self.ask[i] = ts, bid, ask

    def missing(self) -> np.ndarray:
        return np.flatnonzero(self.qts < 0)

    def frame(self, symbol: str) -> pl.DataFrame:
        ok = self.qts >= 0
        return pl.DataFrame(
            {
                "ts": self.grid[ok],
                "symbol": [symbol] * int(ok.sum()),
                "bid_px": self.bid[ok],
                "ask_px": self.ask[ok],
                "mid": (self.bid[ok] + self.ask[ok]) / 2.0,
                "quote_ts": self.qts[ok],
            },
            schema={
                "ts": pl.Int64,
                "symbol": pl.String,
                "bid_px": pl.Float64,
                "ask_px": pl.Float64,
                "mid": pl.Float64,
                "quote_ts": pl.Int64,
            },
        )


def downsample(
    grid: np.ndarray, t: np.ndarray, bid: np.ndarray, ask: np.ndarray, symbol: str
) -> pl.DataFrame:
    s = MinuteSampler(grid)
    s.update(t, bid, ask)
    return s.frame(symbol)


def session_grid(d: date) -> np.ndarray:
    s = session_times(d)
    return np.array(minute_grid(s.open_ns, s.close_ns, 60), dtype=np.int64)


# ---------------------------------------------------------------- network passes


def _window_call(client, limiter, symbols: list[str], start_ns: int, end_ns: int) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    token = None
    while True:
        p = {
            "symbols": ",".join(symbols),
            "start": rfc3339(start_ns),
            "end": rfc3339(end_ns),
            "feed": "iex",
            "limit": 10000,
        }
        if token:
            p["page_token"] = token
        j = get_json(client, f"{DATA_URL}/quotes", p, limiter)
        for sym, qs in (j.get("quotes") or {}).items():
            out.setdefault(sym, []).extend(qs or [])
        token = j.get("next_page_token")
        if not token:
            return out


def _stream_symbol(client, limiter, symbol: str, start_ns: int, end_ns: int, sampler: MinuteSampler) -> int:
    token, n = None, 0
    while True:
        p = {"start": rfc3339(start_ns), "end": rfc3339(end_ns), "feed": "iex", "limit": 10000, "sort": "asc"}
        if token:
            p["page_token"] = token
        j = get_json(client, f"{DATA_URL}/{symbol}/quotes", p, limiter)
        qs = j.get("quotes") or []
        if qs:
            sampler.update(*quotes_to_arrays(qs))
        n += 1
        token = j.get("next_page_token")
        if not token:
            return n


def _last_valid_before(
    client, limiter, symbol: str, ts: int, lookback_s: int
) -> tuple[int, float, float] | None:
    token = None
    for _ in range(5):
        p = {
            "start": rfc3339(ts - lookback_s * NS),
            "end": rfc3339(ts),
            "feed": "iex",
            "limit": 1000,
            "sort": "desc",
        }
        if token:
            p["page_token"] = token
        j = get_json(client, f"{DATA_URL}/{symbol}/quotes", p, limiter)
        qs = j.get("quotes") or []
        for q in qs:
            b, a = float(q.get("bp") or 0), float(q.get("ap") or 0)
            if b > 0 and a > 0 and a >= b:
                return parse_ts_ns(q["t"]), b, a
        token = j.get("next_page_token")
        if not token:
            return None
    return None


def mid_1m_for_day(
    client: httpx.Client,
    limiter: RateLimiter,
    d: date,
    symbols: list[str],
    workers: int = 8,
    window_s: int = WINDOW_S,
) -> tuple[pl.DataFrame, dict]:
    """alpaca_mid_1m rows for one trading day, plus call statistics."""
    grid = session_grid(d)
    samplers = {s: MinuteSampler(grid) for s in symbols}
    stats = {"window_calls": len(grid), "stream_pages": 0, "point_calls": 0, "streamed": []}

    def one_minute(i: int) -> tuple[int, dict[str, list[dict]]]:
        g = int(grid[i])
        return i, _window_call(client, limiter, symbols, g - window_s * NS, g)

    with ThreadPoolExecutor(max_workers=workers) as ex:
        for i, by_sym in ex.map(one_minute, range(len(grid))):
            for sym, qs in by_sym.items():
                if sym in samplers and qs:
                    t, b, a = quotes_to_arrays(qs)
                    # restrict to this grid point's window so a chunk only fills its own minute
                    sub = MinuteSampler(grid[i : i + 1])
                    sub.update(t, b, a)
                    if sub.qts[0] >= 0:
                        samplers[sym].set_point(i, int(sub.qts[0]), float(sub.bid[0]), float(sub.ask[0]))

    to_stream = [s for s in symbols if len(samplers[s].missing()) > STREAM_IF_MISSING]
    start = et_ns(d, PREFETCH_START)
    end = int(grid[-1])

    def stream(sym: str) -> int:
        fresh = MinuteSampler(grid)
        pages = _stream_symbol(client, limiter, sym, start, end, fresh)
        samplers[sym] = fresh
        return pages

    with ThreadPoolExecutor(max_workers=min(workers, max(1, len(to_stream)))) as ex:
        stats["stream_pages"] = sum(ex.map(stream, to_stream))
    stats["streamed"] = to_stream

    jobs = [(s, int(i)) for s in symbols for i in samplers[s].missing()]

    def point(job):
        sym, i = job
        return sym, i, _last_valid_before(client, limiter, sym, int(grid[i]), FALLBACK_LOOKBACK_S)

    with ThreadPoolExecutor(max_workers=workers) as ex:
        for sym, i, res in ex.map(point, jobs):
            if res:
                samplers[sym].set_point(i, *res)
    stats["point_calls"] = len(jobs)

    frames = [samplers[s].frame(s) for s in symbols]
    df = pl.concat(frames, how="vertical_relaxed").sort(["symbol", "ts"])
    return df.select(ALPACA_MID_1M.names), stats


# ---------------------------------------------------------------- daily bars


def fetch_daily_bars(
    client: httpx.Client, limiter: RateLimiter, symbols: list[str], start: date, end: date
) -> tuple[pl.DataFrame, str]:
    """Split-adjusted daily bars; returns (frame, feed used)."""
    for feed in ("sip", "iex"):
        rows, token = [], None
        try:
            while True:
                p = {
                    "symbols": ",".join(symbols),
                    "timeframe": "1Day",
                    "start": start.isoformat(),
                    "end": (end + timedelta(days=1)).isoformat(),
                    "adjustment": "split",
                    "feed": feed,
                    "limit": 10000,
                }
                if token:
                    p["page_token"] = token
                j = get_json(client, f"{DATA_URL}/bars", p, limiter)
                for sym, bars in (j.get("bars") or {}).items():
                    rows.extend(bar_row(sym, b) for b in bars or [])
                token = j.get("next_page_token")
                if not token:
                    break
        except httpx.HTTPStatusError as e:
            if feed == "sip" and e.response.status_code in (401, 403, 422):
                log.warning("sip daily bars refused (%s); falling back to iex", e.response.status_code)
                continue
            raise
        df = pl.DataFrame(rows, schema=_daily_schema()) if rows else pl.from_arrow(ALPACA_DAILY.empty_table())
        df = df.filter(pl.col("date") <= end).unique(["symbol", "date"], keep="last").sort(["symbol", "date"])
        return df, feed
    raise RuntimeError("daily bars unavailable")


def _daily_schema() -> dict:
    return {
        "date": pl.Date,
        "symbol": pl.String,
        "open": pl.Float64,
        "high": pl.Float64,
        "low": pl.Float64,
        "close": pl.Float64,
        "volume": pl.Float64,
    }


def bar_row(sym: str, b: dict) -> dict:
    """Daily bar 't' is midnight ET expressed in UTC (e.g. 2026-11-20T05:00:00Z); the ET date is the bar date."""
    from pmedge.timeutil import et_date

    return {
        "date": et_date(parse_ts_ns(b["t"])),
        "symbol": sym,
        "open": float(b["o"]),
        "high": float(b["h"]),
        "low": float(b["l"]),
        "close": float(b["c"]),
        "volume": float(b["v"]),
    }


def ath_table(bars: pl.DataFrame, symbols: list[str], thresholds: dict[str, float]) -> pl.DataFrame:
    """symbol, ath_close, ath_date, threshold_drop, threshold_price as of each symbol's last bar."""
    rows = []
    for s in symbols:
        b = bars.filter(pl.col("symbol") == s)
        if b.is_empty():
            rows.append({"symbol": s, "ath_close": None, "ath_date": None, "threshold_drop": None})
            continue
        i = int(b["close"].arg_max())
        rows.append(
            {
                "symbol": s,
                "ath_close": float(b["close"][i]),
                "ath_date": b["date"][i],
                "threshold_drop": thresholds.get(s),
            }
        )
    df = pl.DataFrame(
        rows,
        schema={
            "symbol": pl.String,
            "ath_close": pl.Float64,
            "ath_date": pl.Date,
            "threshold_drop": pl.Float64,
        },
    )
    return df.with_columns(
        (pl.col("ath_close") * (1 - pl.col("threshold_drop"))).round(4).alias("threshold_price")
    )

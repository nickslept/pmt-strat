"""W4 features: one row per decision-grid point (session open to exit time, inclusive).

Every value at grid time t uses only data with ts <= t (IEX mids by `ts`, books by `ts_recv`, daily bars
strictly before the day). Output columns: ts (int64), float64 features, is_valid (bool, last).

Rows where is_valid is True contain no NaN. Book columns stay NaN when a book does not exist yet (row is
invalid); stock-side gaps (symbol has no mid yet, no history) are filled with 0.
"""

from __future__ import annotations

import bisect
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import polars as pl

from pmedge.store.book import Book, BookReplay
from pmedge.store.io import read_days, reference_path, table_path
from pmedge.timeutil import MIN_NS, et_ns, minute_grid, session_from_cfg

RET_HORIZONS = (1, 5, 30)  # minutes
VOL_HORIZONS = (5, 30)  # minutes
VOL_SYMBOLS = ("NVDA", "SOXX")
REQUIRED_SYMBOLS = ("NVDA", "SOXX")
NEAR_THRESHOLD = 0.05  # "within 5% of the threshold price"
DEPTH_BAND = 0.05  # 5 cents from the best price on each side
DAILY_VOL_DAYS = 30
BOOK_LOOKBACK_DAYS = 7  # load book events this many calendar days back so the last book carries over
ANT = "ANT"

BOOK_COLS = [
    "pm_yes_bid",
    "pm_yes_ask",
    "pm_yes_mid",
    "pm_yes_spread",
    "pm_yes_bid_sz",
    "pm_yes_ask_sz",
    "pm_no_bid",
    "pm_no_ask",
    "pm_no_bid_sz",
    "pm_no_ask_sz",
    "pm_yes_imbalance",
    "pm_yes_depth_bid_5c",
    "pm_yes_depth_ask_5c",
    "pm_book_age_s",
    "pm_yes_mid_chg_prev",
    "pm_yes_mid_chg_open",
    "pm_n_updates_today",
]


# ---------------------------------------------------------------- inputs


def load_daily_bars(root: Path) -> pl.DataFrame:
    p = reference_path(root, "daily_bars")
    if not p.exists():
        return pl.DataFrame(schema={"date": pl.Date, "symbol": pl.Utf8, "close": pl.Float64})
    return pl.read_parquet(p, columns=["date", "symbol", "close"])


def book_days(day: date) -> list[date]:
    return [day - timedelta(days=k) for k in range(BOOK_LOOKBACK_DAYS, -1, -1)]


def missing_inputs(root: Path, day: date) -> list[str]:
    """Names of inputs that block building `day` (empty list = buildable)."""
    out = []
    if not table_path(root, "alpaca_mid_1m", day).exists():
        out.append("alpaca_mid_1m")
    if not any(table_path(root, "pm_book_events", d).exists() for d in book_days(day)):
        out.append("pm_book_events")
    if not reference_path(root, "daily_bars").exists():
        out.append("daily_bars")
    return out


# ---------------------------------------------------------------- stock helpers


class _MidSeries:
    """Sorted session mids of one symbol; asof lookups by numpy searchsorted."""

    def __init__(self, ts: np.ndarray, mid: np.ndarray):
        self.ts, self.mid = ts, mid
        self.cummax = np.maximum.accumulate(mid) if len(mid) else mid

    @property
    def first_ts(self) -> int | None:
        return int(self.ts[0]) if len(self.ts) else None

    def _idx(self, x: np.ndarray) -> np.ndarray:
        return np.searchsorted(self.ts, x, side="right") - 1

    def asof(self, x: np.ndarray, arr: np.ndarray | None = None) -> np.ndarray:
        arr = self.mid if arr is None else arr
        if not len(self.ts):
            return np.full(np.shape(x), np.nan)
        i = self._idx(x)
        return np.where(i >= 0, arr[np.clip(i, 0, None)], np.nan)


def _mid_series(mids: pl.DataFrame, open_ns: int) -> dict[str, _MidSeries]:
    m = mids.filter(
        (pl.col("ts") >= open_ns)
        & pl.col("mid").is_not_null()
        & pl.col("mid").is_not_nan()
        & (pl.col("mid") > 0)
    ).sort(["symbol", "ts"])
    out = {}
    for (sym,), g in m.group_by(["symbol"], maintain_order=True):
        out[sym] = _MidSeries(g["ts"].to_numpy().astype(np.int64), g["mid"].to_numpy().astype(np.float64))
    return out


def _log(a: np.ndarray, b) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.log(a / b)


def _daily_stats(daily: pl.DataFrame, day: date, symbols: list[str]) -> dict[str, dict[str, float]]:
    """prev close, ATH close, 30-day close-to-close vol, all from bars strictly before `day`."""
    d = daily.filter((pl.col("date") < day) & pl.col("symbol").is_in(symbols)).sort(["symbol", "date"])
    out: dict[str, dict[str, float]] = {}
    for (sym,), g in d.group_by(["symbol"], maintain_order=True):
        c = g["close"].drop_nulls().to_numpy().astype(np.float64)
        c = c[c > 0]
        if not len(c):
            continue
        r = np.diff(np.log(c[-(DAILY_VOL_DAYS + 1) :]))
        out[sym] = {
            "prev_close": float(c[-1]),
            "ath_close": float(c.max()),
            "vol30": float(r.std(ddof=1)) if len(r) >= 2 else np.nan,
        }
    return out


# ---------------------------------------------------------------- book helpers


def _mid(b: Book) -> float:
    bid = b.best_bid if b.best_bid is not None else 0.0
    ask = b.best_ask if b.best_ask is not None else 1.0
    return (bid + ask) / 2


def _book_features(
    replay: BookReplay, grid: np.ndarray, open_ns: int, day_start_ns: int
) -> dict[str, np.ndarray]:
    n = len(grid)
    out = {c: np.full(n, np.nan) for c in BOOK_COLS}
    yes_times = replay.update_times("yes")
    yes_mids = [_mid(replay.at(ts, "yes")) for ts in yes_times]
    all_times = sorted(set(yes_times) | set(replay.update_times("no")))
    today0 = bisect.bisect_left(all_times, day_start_ns)
    i_open = bisect.bisect_right(yes_times, open_ns) - 1
    i_open = max(i_open, 0)  # no book at the open: first book of the session stands in once it exists
    for k, t in enumerate(grid.tolist()):
        out["pm_n_updates_today"][k] = bisect.bisect_right(all_times, t) - today0
        y, no = replay.at(t, "yes"), replay.at(t, "no")
        if no is not None:
            out["pm_no_bid"][k] = no.best_bid if no.best_bid is not None else 0.0
            out["pm_no_ask"][k] = no.best_ask if no.best_ask is not None else 1.0
            out["pm_no_bid_sz"][k] = no.bid_size
            out["pm_no_ask_sz"][k] = no.ask_size
        if y is None:
            continue
        bid = y.best_bid if y.best_bid is not None else 0.0
        ask = y.best_ask if y.best_ask is not None else 1.0
        bs, as_ = y.bid_size, y.ask_size
        out["pm_yes_bid"][k], out["pm_yes_ask"][k] = bid, ask
        out["pm_yes_mid"][k] = (bid + ask) / 2
        out["pm_yes_spread"][k] = round(ask - bid, 6)
        out["pm_yes_bid_sz"][k], out["pm_yes_ask_sz"][k] = bs, as_
        out["pm_yes_imbalance"][k] = (bs - as_) / (bs + as_) if bs + as_ > 0 else 0.0
        out["pm_yes_depth_bid_5c"][k] = sum(s for p, s in y.bids if p >= bid - DEPTH_BAND - 1e-9)
        out["pm_yes_depth_ask_5c"][k] = sum(s for p, s in y.asks if p <= ask + DEPTH_BAND + 1e-9)
        out["pm_book_age_s"][k] = y.age_s
        i = bisect.bisect_right(yes_times, t) - 1
        out["pm_yes_mid_chg_prev"][k] = yes_mids[i] - yes_mids[i - 1] if i >= 1 else 0.0
        out["pm_yes_mid_chg_open"][k] = yes_mids[i] - yes_mids[i_open] if i >= i_open else 0.0
    return out


# ---------------------------------------------------------------- main


def build_features(
    cfg,
    day: date,
    root: Path | None = None,
    daily: pl.DataFrame | None = None,
    mids: pl.DataFrame | None = None,
    replay: BookReplay | None = None,
) -> pl.DataFrame:
    """Feature frame for one trading day. `daily`, `mids`, `replay` may be passed preloaded."""
    root = Path(root) if root is not None else cfg.data.root_path
    sess = session_from_cfg(day, cfg)
    grid = np.array(minute_grid(sess.open_ns, sess.exit_ns, cfg.grid.snapshot_interval_s), dtype=np.int64)
    n = len(grid)
    if daily is None:
        daily = load_daily_bars(root)
    if mids is None:
        mids = read_days(root, "alpaca_mid_1m", [day])
    if replay is None:
        replay = BookReplay.from_days(root, book_days(day))

    symbols = list(cfg.symbols)
    series = _mid_series(mids, sess.open_ns)
    stats = _daily_stats(daily, day, symbols)
    cols: dict[str, np.ndarray] = {}
    nan = np.full(n, np.nan)

    # --- stock moves: lookups at t - k minutes, clamped to the first session mid
    max_lag = max(max(RET_HORIZONS), max(VOL_HORIZONS))
    lags = np.arange(max_lag + 1, dtype=np.int64) * MIN_NS
    lag_times = grid[:, None] - lags[None, :]  # n x (max_lag+1)
    mat: dict[str, np.ndarray] = {}
    rets: dict[str, dict[str, np.ndarray]] = {}
    for sym in symbols:
        s = series.get(sym)
        if s is None or s.first_ts is None:
            m = np.full(lag_times.shape, np.nan)
            open_mid = np.nan
        else:
            m = s.asof(np.maximum(lag_times, s.first_ts))
            m[grid < s.first_ts, :] = np.nan  # nothing seen yet at t
            open_mid = s.mid[0]
        mat[sym] = m
        r = {f"ret_{h}m": _log(m[:, 0], m[:, h]) for h in RET_HORIZONS}
        r["ret_open"] = _log(m[:, 0], open_mid)
        pc = stats.get(sym, {}).get("prev_close", np.nan)
        r["ret_prevclose"] = _log(m[:, 0], pc)
        rets[sym] = r
        for k, v in r.items():
            cols[f"{k}_{sym}"] = v

    ret_keys = list(next(iter(rets.values())).keys()) if rets else []
    named = [s for s in cfg.named_stocks if s in rets]
    for k in ret_keys:
        stack = np.vstack([rets[s][k] for s in named]) if named else np.full((1, n), np.nan)
        cnt = np.sum(~np.isnan(stack), axis=0)
        tot = np.nansum(stack, axis=0)
        cols[f"basket_{k}"] = np.where(cnt > 0, tot / np.maximum(cnt, 1), np.nan)
        if "SOXX" in rets and "QQQ" in rets:
            cols[f"soxx_qqq_{k}"] = rets["SOXX"][k] - rets["QQQ"][k]
        else:
            cols[f"soxx_qqq_{k}"] = nan.copy()

    # --- distance to the rules
    near = np.zeros(n)
    for sym, drop in cfg.thresholds.items():
        st = stats.get(sym, {})
        thr = st.get("ath_close", np.nan) * (1 - drop)
        cur = mat[sym][:, 0] if sym in mat else nan
        dist = _log(cur, thr)
        cols[f"thr_dist_{sym}"] = dist
        vol = st.get("vol30", np.nan)
        cols[f"thr_dist_vol_{sym}"] = dist / vol if vol and np.isfinite(vol) and vol > 0 else nan.copy()
        near += np.nan_to_num(cur / thr - 1 < NEAR_THRESHOLD, nan=0.0)  # NaN compares False
    cols["thr_n_within_5pct"] = near

    ant = series.get(ANT)
    ant_mid = mat[ANT][:, 0] if ANT in mat else nan
    cols["ant_drop_ath_close"] = _log(ant_mid, stats.get(ANT, {}).get("ath_close", np.nan))
    if ant is not None and ant.first_ts is not None:
        cols["ant_drop_intraday_max"] = _log(ant_mid, ant.asof(grid, ant.cummax))
    else:
        cols["ant_drop_intraday_max"] = nan.copy()
    cols["has_ant"] = (~np.isnan(ant_mid)).astype(np.float64)

    # --- realized vol of 1-minute log returns: sqrt(sum r^2) over the last 5 / 30 minutes
    for sym in VOL_SYMBOLS:
        m = mat.get(sym, np.full(lag_times.shape, np.nan))
        r1 = np.log(m[:, :-1]) - np.log(m[:, 1:])  # column j: return ending at t - j min
        for h in VOL_HORIZONS:
            cols[f"rvol_{h}m_{sym}"] = np.sqrt(np.sum(r1[:, :h] ** 2, axis=1))

    # stock side: unseen symbols / missing history -> 0
    for k in cols:
        cols[k] = np.nan_to_num(cols[k], nan=0.0, posinf=0.0, neginf=0.0)

    # --- polymarket book
    day_start = et_ns(day, "00:00")
    cols.update(_book_features(replay, grid, sess.open_ns, day_start))

    # --- time
    cols["minutes_since_open"] = (grid - sess.open_ns) / MIN_NS
    cols["minutes_to_close"] = (sess.close_ns - grid) / MIN_NS
    cols["day_of_week"] = np.full(n, float(day.weekday()))

    # --- validity
    have_books = ~np.isnan(cols["pm_yes_mid"]) & ~np.isnan(cols["pm_no_bid"])
    have_mids = np.ones(n, dtype=bool)
    for sym in REQUIRED_SYMBOLS:
        s = series.get(sym)
        have_mids &= (grid >= s.first_ts) if s is not None and s.first_ts is not None else False
    in_session = (grid >= sess.open_ns) & (grid <= sess.close_ns)
    is_valid = have_books & have_mids & in_session

    return pl.DataFrame(
        {"ts": grid, **{k: v.astype(np.float64) for k, v in cols.items()}, "is_valid": is_valid}
    )

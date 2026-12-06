"""Coverage report for the historical load: Predexon snapshots vs Polymarket trades, book age on the minute grid,
and Alpaca minute-mid completeness. Writes data/reports/coverage.md and prints a short summary.

    uv run python scripts/check_coverage.py --start 2026-09-22 --end 2026-12-04
"""

from __future__ import annotations

import argparse
import sys
from datetime import timedelta

import numpy as np
import polars as pl

from pmedge.config import load_settings
from pmedge.store.io import read_days
from pmedge.timeutil import ET as ET_TZ
from pmedge.timeutil import NS, et_ns, from_ns, minute_grid, parse_date, session_from_cfg, trading_days

MATCH_S = 60


def nearest_gaps(trade_ts: np.ndarray, snap_ts: np.ndarray) -> np.ndarray:
    """Signed gap (snapshot - trade) in seconds to the nearest snapshot; nan if there are no snapshots."""
    if len(snap_ts) == 0:
        return np.full(len(trade_ts), np.nan)
    snap_ts = np.sort(snap_ts)
    i = np.searchsorted(snap_ts, trade_ts)
    lo = snap_ts[np.clip(i - 1, 0, len(snap_ts) - 1)]
    hi = snap_ts[np.clip(i, 0, len(snap_ts) - 1)]
    g_lo, g_hi = lo - trade_ts, hi - trade_ts
    return np.where(np.abs(g_lo) <= np.abs(g_hi), g_lo, g_hi) / NS


def book_ages(grid: np.ndarray, snap_ts: np.ndarray) -> np.ndarray:
    """Age in seconds of the latest snapshot at or before each grid point (nan if none)."""
    snap_ts = np.sort(snap_ts)
    i = np.searchsorted(snap_ts, grid, side="right") - 1
    return np.where(i >= 0, (grid - snap_ts[np.clip(i, 0, None)]) / NS, np.nan)


def fmt_ts(ns: int) -> str:
    return from_ns(int(ns), ET_TZ).strftime("%Y-%m-%d %H:%M:%S ET")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--start", default=None)
    ap.add_argument("--end", default=None)
    ap.add_argument("--config", default=None)
    a = ap.parse_args(argv)
    cfg = load_settings(a.config)
    root = cfg.data.root_path
    start = parse_date(a.start or cfg.data.history_start)
    end = parse_date(a.end or cfg.data.history_end)
    cal = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    # one extra calendar day on each side so trades near midnight can match snapshots on the next/previous date
    book = read_days(root, "pm_book_events", [start - timedelta(days=1), *cal, end + timedelta(days=1)])
    trades = read_days(root, "pm_trades", cal).sort("ts_exch")
    snaps = book.select(["ts_exch", "outcome"]).unique()
    snap_by = {oc: snaps.filter(pl.col("outcome") == oc)["ts_exch"].to_numpy() for oc in ("yes", "no")}
    snap_any = np.unique(snaps["ts_exch"].to_numpy())

    out: list[str] = [f"# Coverage report {start} to {end}", ""]
    summary: list[str] = []

    # ---------------- trades vs snapshots
    t_ts = trades["ts_exch"].to_numpy()
    gaps_same = np.full(len(t_ts), np.nan)
    for oc in ("yes", "no"):
        m = (trades["outcome"] == oc).to_numpy()
        gaps_same[m] = nearest_gaps(t_ts[m], snap_by[oc])
    gaps_any = nearest_gaps(t_ts, snap_any)
    absg = np.abs(gaps_same)
    matched = int(np.sum(absg <= MATCH_S))
    out += ["## Polymarket trades vs nearest Predexon snapshot (same outcome token)", ""]
    out.append(
        f"- trades: {len(t_ts)}; snapshot timestamps: yes {len(snap_by['yes'])}, no {len(snap_by['no'])}"
    )
    out.append(f"- trades with a snapshot within {MATCH_S} s: {matched} ({matched / max(len(t_ts), 1):.1%})")
    if len(t_ts):
        qs = [0.5, 0.9, 0.99, 1.0]
        out.append(
            "- |gap| quantiles (s): "
            + ", ".join(f"p{int(q * 100)}={np.nanquantile(absg, q):.1f}" for q in qs)
        )
        for lim in (1, 5, 10, 30, 60):
            out.append(f"- |gap| <= {lim} s: {int(np.sum(absg <= lim))}")
        after = int(np.sum((gaps_same >= 0) & (gaps_same <= MATCH_S)))
        out.append(f"- snapshot at or after the trade within {MATCH_S} s: {after}")
        out.append(
            f"- gap to nearest snapshot of either token <= {MATCH_S} s: {int(np.sum(np.abs(gaps_any) <= 60))}"
        )
    summary.append(f"trades {len(t_ts)}, with snapshot within {MATCH_S}s: {matched}")
    bad = trades.with_columns(pl.Series("gap_s", gaps_same)).filter(
        pl.col("gap_s").is_nan() | (pl.col("gap_s").abs() > MATCH_S)
    )
    out += ["", f"### Trades with no snapshot within {MATCH_S} s ({len(bad)})", ""]
    if len(bad):
        out.append("| time | outcome | side | price | size | gap to nearest (s) |")
        out.append("|---|---|---|---|---|---|")
        for r in bad.iter_rows(named=True):
            out.append(
                f"| {fmt_ts(r['ts_exch'])} | {r['outcome']} | {r['taker_side']} | {r['price']:.3f} "
                f"| {r['size']:.2f} | {r['gap_s']:.0f} |"
            )
    else:
        out.append("None.")

    # ---------------- per trading day
    yes_snaps = np.sort(snap_by["yes"])
    out += ["", "## Per trading day (market hours, book age on the minute grid 09:30 to last entry)", ""]
    out.append("| date | trades 09:30-16:00 | snapshots 09:30-16:00 | median age (min) | max age (min) |")
    out.append("|---|---|---|---|---|")
    all_ages = []
    for d in trading_days(start, end):
        s = session_from_cfg(d, cfg)
        n_tr = int(np.sum((t_ts >= s.open_ns) & (t_ts <= s.close_ns)))
        n_sn = int(np.sum((yes_snaps >= s.open_ns) & (yes_snaps <= s.close_ns)))
        grid = np.array(minute_grid(s.open_ns, s.last_entry_ns, 60), dtype=np.int64)
        ages = book_ages(grid, yes_snaps) if len(yes_snaps) else np.full(len(grid), np.nan)
        all_ages.append(ages)
        med = np.nanmedian(ages) / 60 if np.isfinite(ages).any() else float("nan")
        mx = np.nanmax(ages) / 60 if np.isfinite(ages).any() else float("nan")
        out.append(f"| {d} | {n_tr} | {n_sn} | {med:.0f} | {mx:.0f} |")
    if all_ages:
        aa = np.concatenate(all_ages)
        line = (
            f"book age on the grid: median {np.nanmedian(aa) / 60:.0f} min, p90 {np.nanquantile(aa, 0.9) / 60:.0f} min, "
            f"share older than 15 min {np.mean(aa > 900):.0%}"
        )
        out += ["", "- " + line]
        summary.append(line)

    # ---------------- weekend / holiday snapshots
    nontrading = [d for d in cal if d not in set(trading_days(start, end))]
    n_off = sum(
        int(np.sum((yes_snaps >= et_ns(d, "00:00")) & (yes_snaps < et_ns(d + timedelta(days=1), "00:00"))))
        for d in nontrading
    )
    out.append(f"- snapshots (yes) on weekends/holidays: {n_off}")

    # ---------------- alpaca minute mids
    days = trading_days(start, end)
    mids = read_days(root, "alpaca_mid_1m", days)
    out += ["", "## Alpaca IEX minute mids (09:30 to close)", ""]
    if mids.is_empty():
        out.append("No alpaca_mid_1m files found.")
        summary.append("alpaca_mid_1m: none")
    else:
        mids = mids.with_columns(
            pl.from_epoch("ts", time_unit="ns")
            .dt.replace_time_zone("UTC")
            .dt.convert_time_zone(str(ET_TZ))
            .dt.date()
            .alias("d"),
            ((pl.col("ts") - pl.col("quote_ts")) / NS).alias("age_s"),
        )
        expected = {
            d: len(minute_grid(session_from_cfg(d, cfg).open_ns, session_from_cfg(d, cfg).close_ns))
            for d in days
        }
        per = (
            mids.group_by(["symbol", "d"])
            .agg(
                pl.len().alias("rows"),
                (pl.col("age_s") > 60).sum().alias("stale60"),
                pl.col("age_s").max().alias("max_age_s"),
            )
            .with_columns(pl.col("d").replace_strict(expected, default=None).alias("expected"))
            .with_columns((pl.col("expected") - pl.col("rows")).alias("missing"))
        )
        present = set(zip(per["symbol"].to_list(), per["d"].to_list(), strict=True))
        loaded = set(per["d"].to_list())
        absent = [(s, d) for d in days if d in loaded for s in cfg.symbols if (s, d) not in present]
        out.append(f"- trading days loaded: {len(loaded)} of {len(days)}")
        out.append("| symbol | days | minutes missing | stale > 60 s | worst day (stale) | max age (s) |")
        out.append("|---|---|---|---|---|---|")
        for s in cfg.symbols:
            p = per.filter(pl.col("symbol") == s)
            if p.is_empty():
                out.append(f"| {s} | 0 | - | - | - | - |")
                continue
            w = p.sort("stale60", descending=True).row(0, named=True)
            out.append(
                f"| {s} | {len(p)} | {int(p['missing'].sum())} | {int(p['stale60'].sum())} "
                f"| {w['d']} ({w['stale60']}) | {p['max_age_s'].max():.0f} |"
            )
        out.append("")
        absent_s = sorted({s for s, _ in absent})
        out.append(
            f"- symbol-days with no file rows: {len(absent)}"
            + (f" (symbols: {', '.join(absent_s)}; ANT listed only from 2026-11-19)" if absent else "")
        )
        tot_missing = int(per["missing"].sum())
        tot_stale = int(per["stale60"].sum())
        line = f"alpaca_mid_1m: {len(per)} symbol-days, {tot_missing} minutes missing, {tot_stale} minutes with quote older than 60 s"
        out.append("- " + line)
        summary.append(line)

    rp = root / "reports" / "coverage.md"
    rp.parent.mkdir(parents=True, exist_ok=True)
    rp.write_text("\n".join(out) + "\n", encoding="utf-8")
    print("\n".join(summary))
    print(f"report: {rp}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

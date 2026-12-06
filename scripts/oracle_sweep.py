"""Perfect-foresight sweep: how much could the trading rules earn with a perfect signal, per rule setting?

uv run python scripts/oracle_sweep.py [--start 2026-09-22] [--end 2026-12-04] [--targets 0.01 0.02 0.03] [--stops 0.03 0.06 0.10]

For each (profit_per_share, stop_distance), labels are rebuilt and the backtest is run with p_cal = label on every
day. This is an upper bound for any model under those rules (see the oracle note in the report); it changes no
default setting. Writes data/reports/oracle_sweep.md.
"""

from __future__ import annotations

import argparse
import itertools

import polars as pl

from pmedge.backtest.engine import run_backtest
from pmedge.config import load_settings
from pmedge.labels.triple_barrier import label_day, load_replay
from pmedge.report.metrics import capital_stats, compute
from pmedge.store.io import available_days
from pmedge.timeutil import et_date, trading_days


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2026-09-22")
    ap.add_argument("--end", default="2026-12-04")
    ap.add_argument("--targets", type=float, nargs="*", default=[0.01, 0.02, 0.03])
    ap.add_argument("--stops", type=float, nargs="*", default=[0.03, 0.06, 0.10])
    ap.add_argument("--config")
    a = ap.parse_args()
    base = load_settings(a.config)
    root = base.data.root_path
    have = set(available_days(root, "pm_book_events"))
    days = [d for d in trading_days(a.start, a.end) if d in have]
    rows = []
    for tgt, stop in itertools.product(a.targets, a.stops):
        cfg = base.with_overrides(**{"trading.profit_per_share": tgt, "trading.stop_distance": stop})
        labs = pl.concat([label_day(load_replay(root, d), cfg, d) for d in days])
        preds = labs.select(
            "ts",
            "outcome",
            pl.col("label").cast(pl.Float64).alias("p_raw"),
            pl.col("label").cast(pl.Float64).alias("p_cal"),
            pl.lit("oracle").alias("model_id"),
            pl.lit("oracle").alias("fold_id"),
        )
        r = run_backtest(cfg, preds, root, days=days)
        m = compute(r.trade_log, r.equity_daily, cfg.trading.bankroll)
        by_day = r.equity_daily.sort("pnl", descending=True).head(3)
        cap = capital_stats(r.trade_log)
        win_days = (
            labs.filter(pl.col("label") == 1)
            .select(pl.col("ts").map_elements(et_date, return_dtype=pl.Date))
            .unique()
            .height
        )
        rows.append(
            {
                "target_c": round(100 * tgt, 2),
                "stop_c": round(100 * stop, 2),
                "label_rate_yes": float(labs.filter(pl.col("outcome") == "yes")["label"].mean()),
                "label_rate_no": float(labs.filter(pl.col("outcome") == "no")["label"].mean()),
                "net_pnl": m["net_pnl"],
                "lots": m["lots"],
                "days_traded": m["days_traded"],
                "hit_rate": m["hit_rate"],
                "max_dd": m["max_drawdown"],
                "peak_capital": cap["peak_capital"],
                "return_on_peak": cap["return_on_peak"],
                "label_days": win_days,
                "best_days": ", ".join(f"{d} {p:+.0f}" for d, p in by_day.select("date", "pnl").iter_rows()),
            }
        )
        print(rows[-1])
    df = pl.DataFrame(rows)
    out = [
        f"# Oracle sweep, {days[0]} to {days[-1]} ({len(days)} trading days)\n",
        "Perfect foresight of each label, same trading rules otherwise. Upper bound, not a forecast.\n",
        "| Target (¢ after fees) | Stop (¢) | Label rate yes | Label rate no | Days with a winning minute | Net P&L | Lots | Days traded | Hit rate | Max DD | Peak capital | Return on peak | Best days |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in df.iter_rows(named=True):
        out.append(
            f"| {r['target_c']:g} | {r['stop_c']:g} | {100 * r['label_rate_yes']:.1f}% | {100 * r['label_rate_no']:.1f}% | "
            f"{r['label_days']} | ${r['net_pnl']:,.2f} | {r['lots']} | {r['days_traded']} | {100 * r['hit_rate']:.0f}% | "
            f"${r['max_dd']:,.2f} | ${r['peak_capital']:,.0f} | "
            f"{'n/a' if r['return_on_peak'] is None else f'{100 * r["return_on_peak"]:.1f}%'} | {r['best_days']} |"
        )
    (root / "reports").mkdir(parents=True, exist_ok=True)
    (root / "reports" / "oracle_sweep.md").write_text("\n".join(out) + "\n", encoding="utf-8")
    print("\n".join(out))


if __name__ == "__main__":
    main()

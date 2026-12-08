"""Midpoint-move regression: labels -> walk-forward regression -> backtests -> Markdown report.

uv run python scripts/run_move.py [--config config/default.yaml] [--data-root DIR] [--label-root DIR]
    [--start 2026-09-22] [--end 2026-11-13] [--horizons 15 30 60] [--windows 10 20 30] [--shares 50]
    [--margins 0 0.01] [--objective reg:squarederror] [--clip 0.05] [--rebuild-labels] [--run-id NAME]

--data-root holds features and pm_book_events (pmdata books only); default: the config's data root.
--label-root receives the move_labels table and the run folder (runs/<run_id>/); default: --data-root.
Days: every trading day with features in [start, end]. Per (horizon, window): walk-forward regression, fit
statistics on test days, and backtests with raw and calibrated predictions at each margin, plus a perfect-
foresight run (prediction = the actual move) on the same test days as the upper bound of the rule.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

import numpy as np
import polars as pl

from pmedge.backtest.move_engine import MoveRule, run_move_backtest
from pmedge.config import load_settings
from pmedge.labels.move import TABLE, build_move_labels
from pmedge.model.regression import fit_stats, run_regression_walkforward
from pmedge.report.metrics import capital_stats, compute
from pmedge.store.io import available_days, table_path
from pmedge.timeutil import trading_days


def bt_row(cfg, res, label: str) -> dict:
    m = compute(res.trade_log, res.equity_daily, cfg.trading.bankroll)
    cap = capital_stats(res.trade_log)
    eq = res.equity_daily.sort("pnl", descending=True)
    top = eq.filter(pl.col("pnl") > 0).head(2) if len(eq) else eq
    top2 = float(top["pnl"].sum()) if len(top) else 0.0
    best = (
        ", ".join(f"{d} ${p:+.2f}" for d, p in top.select("date", "pnl").iter_rows()) if len(top) else "none"
    )
    return {
        "run": label,
        "lots": m["lots"],
        "days_traded": m["days_traded"],
        "test_days": m["test_days"],
        "net_pnl": m["net_pnl"],
        "pnl_ex_best2": m["net_pnl"] - top2,
        "best_days": best,
        "pnl_per_share": m["pnl_per_share"],
        "win_rate": m["win_rate"],
        "fees": m["fees"],
        "max_drawdown": m["max_drawdown"],
        "peak_capital": cap["peak_capital"],
        "exit_mix": {k: round(v, 3) for k, v in m["exit_mix"].items() if v},
    }


def fmt(v, kind="f"):
    if v is None or (isinstance(v, float) and not np.isfinite(v)):
        return "n/a"
    if kind == "$":
        return f"${v:,.2f}"
    if kind == "%":
        return f"{v:.1%}"
    if kind == "c":
        return f"{v * 100:.2f}c"
    return f"{v:.3f}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config")
    ap.add_argument("--data-root")
    ap.add_argument("--label-root")
    ap.add_argument("--start")
    ap.add_argument("--end")
    ap.add_argument("--horizons", type=int, nargs="*", default=[15, 30, 60])
    ap.add_argument("--windows", type=int, nargs="*", default=[10, 20, 30])
    ap.add_argument("--shares", type=float, default=50)
    ap.add_argument("--margins", type=float, nargs="*", default=[0.0, 0.01])
    ap.add_argument("--objective", default="reg:squarederror")
    ap.add_argument("--clip", type=float, default=None)
    ap.add_argument("--rebuild-labels", action="store_true")
    ap.add_argument("--run-id", default=datetime.now().strftime("move_%Y%m%d_%H%M"))
    a = ap.parse_args()

    cfg = load_settings(a.config)
    data_root = Path(a.data_root) if a.data_root else cfg.data.root_path
    label_root = Path(a.label_root) if a.label_root else data_root
    start, end = a.start or cfg.data.history_start, a.end or cfg.data.history_end
    feat_days = set(available_days(data_root, "features"))
    days = [d for d in trading_days(start, end) if d in feat_days]
    if not days:
        raise SystemExit("no feature days in range")
    horizons = sorted(a.horizons)
    for d in days:
        if a.rebuild_labels or not table_path(label_root, TABLE, d).exists():
            build_move_labels(cfg, d, data_root, label_root, horizons)
    run = label_root / "runs" / a.run_id
    run.mkdir(parents=True, exist_ok=True)
    cfg.dump_json(run / "config.json")

    # label overview: how big are moves vs the cost of a round trip
    labs = pl.concat(
        [pl.read_parquet(table_path(label_root, TABLE, d)) for d in days], how="vertical_relaxed"
    )
    overview = []
    for h in horizons:
        y = labs[f"move_{h}m"].to_numpy()
        overview.append(
            {
                "horizon": h,
                "minutes": len(y),
                "share_zero": float(np.mean(y == 0)),
                "mean_abs": float(np.mean(np.abs(y))),
                "p95_abs": float(np.quantile(np.abs(y), 0.95)),
                "share_abs_ge_2c": float(np.mean(np.abs(y) >= 0.02 - 1e-9)),
                "share_abs_ge_3c": float(np.mean(np.abs(y) >= 0.03 - 1e-9)),
            }
        )

    fits, bts, folds_all = [], [], []
    for h in horizons:
        for w in a.windows:
            wcfg = cfg.with_overrides(**{"model.train_window_days": w})
            preds, folds = run_regression_walkforward(
                wcfg, data_root, label_root, days, h, w, objective=a.objective, clip=a.clip
            )
            if not len(preds):
                print(f"h={h} w={w}: no test days")
                continue
            tag = f"h{h}_w{w}"
            preds.write_parquet(run / f"predictions_{tag}.parquet")
            folds_all.append(folds.with_columns(pl.lit(h).alias("horizon"), pl.lit(w).alias("window")))
            y = preds["label"].to_numpy()
            for col in ("pred_raw", "pred_cal"):
                s = fit_stats(preds[col].to_numpy(), y)
                per_day = [
                    fit_stats(g[col].to_numpy(), g["label"].to_numpy())["corr"]
                    for _, g in preds.group_by("day")
                ]
                s["mean_daily_corr"] = float(np.nanmean(per_day))
                s.update(horizon=h, window=w, pred=col, test_days=preds["day"].n_unique())
                fits.append(s)
            test_days = sorted(preds["day"].unique().to_list())
            for margin in a.margins:
                rule = MoveRule(horizon_min=h, shares=a.shares, margin=margin)
                for col in ("pred_raw", "pred_cal"):
                    res = run_move_backtest(cfg, preds, data_root, rule, col=col, days=test_days)
                    r = bt_row(cfg, res, f"{tag} {col} m{margin}")
                    r.update(horizon=h, window=w, pred=col, margin=margin)
                    bts.append(r)
                    print(r["run"], r["lots"], round(r["net_pnl"], 2))
                res = run_move_backtest(cfg, preds, data_root, rule, col="label", days=test_days)
                r = bt_row(cfg, res, f"{tag} oracle m{margin}")
                r.update(horizon=h, window=w, pred="oracle", margin=margin)
                bts.append(r)
                print(r["run"], r["lots"], round(r["net_pnl"], 2))

    pl.concat(folds_all, how="diagonal_relaxed").write_csv(run / "folds.csv")
    (run / "results.json").write_text(
        json.dumps(
            {"days": [str(d) for d in days], "overview": overview, "fits": fits, "backtests": bts},
            indent=2,
            default=str,
        )
    )
    write_report(run, cfg, a, days, overview, fits, bts)
    print(f"report: {run / 'report.md'}")


def write_report(run: Path, cfg, a, days, overview, fits, bts) -> None:
    tr = cfg.trading
    L = []
    L.append("# Midpoint-move regression: backtest report\n")
    L.append(
        f"Generated {datetime.now():%Y-%m-%d %H:%M} local. Market: {cfg.market.name} (tick {cfg.market.tick_size}). "
        f"Data {days[0]} to {days[-1]} ({len(days)} trading days with features). Books: pmdata only. "
        "Stocks: Alpaca IEX midpoint. All numbers are walk-forward test days only, after taker fees.\n"
    )
    L.append(
        "Model: XGBoost regressor on the existing feature table predicting the Yes midpoint move over the horizon "
        f"(objective {a.objective}{', targets clipped at ' + str(a.clip) if a.clip else ''}); rolling windows, "
        f"{cfg.model.calib_days} calibration days (linear rescale for `pred_cal`), {cfg.model.test_days} test day per fold.\n"
    )
    L.append(
        f"Rule: every minute 09:30 to 15:30, buy {a.shares:g} shares of Yes if predicted move minus round-trip cost "
        "(Yes spread + taker fees at ask and bid) exceeds the margin, or No if the predicted down move does; "
        f"exit at the horizon (selling into the bids), the {tr.stop_distance * 100:g}c stop, or the 15:50 exit. "
        f"Max {tr.max_position_per_side} shares per side, latency {tr.latency_ms} ms. "
        "The oracle row uses the actual move as the prediction (upper bound of this rule).\n"
    )
    L.append("## How big are the moves\n")
    L.append("| Horizon | Minutes | No move | Mean abs move | 95th pct abs | Abs move >= 2c | >= 3c |")
    L.append("|---|---|---|---|---|---|---|")
    for o in overview:
        L.append(
            f"| {o['horizon']} min | {o['minutes']} | {o['share_zero']:.1%} | {o['mean_abs'] * 100:.2f}c | "
            f"{o['p95_abs'] * 100:.2f}c | {o['share_abs_ge_2c']:.1%} | {o['share_abs_ge_3c']:.1%} |"
        )
    L.append("\n## Out-of-sample fit (predicted vs actual move)\n")
    L.append(
        "R2 vs zero = skill over predicting no move; R2 = usual R2 around the test mean; sign hit = predicted "
        "direction right, over minutes with a nonzero move.\n"
    )
    L.append(
        "| Horizon | Window | Pred | Test days | Corr | Mean daily corr | Spearman | R2 vs zero | R2 | Sign hit |"
    )
    L.append("|---|---|---|---|---|---|---|---|---|---|")
    for f in fits:
        L.append(
            f"| {f['horizon']} | {f['window']} | {f['pred']} | {f['test_days']} | {fmt(f['corr'])} | "
            f"{fmt(f['mean_daily_corr'])} | {fmt(f['spearman'])} | {fmt(f['r2_vs_zero'])} | {fmt(f['r2'])} | "
            f"{fmt(f['sign_hit'], '%')} |"
        )
    L.append("\n## Backtests\n")
    L.append(
        "| Horizon | Window | Pred | Margin | Lots | Days traded | Net P&L | P&L w/o best 2 days | Best days | "
        "P&L/share | Win rate | Fees | Max DD | Peak capital | Exits |"
    )
    L.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for b in bts:
        L.append(
            f"| {b['horizon']} | {b['window']} | {b['pred']} | {b['margin'] * 100:g}c | {b['lots']} | "
            f"{b['days_traded']}/{b['test_days']} | {fmt(b['net_pnl'], '$')} | {fmt(b['pnl_ex_best2'], '$')} | "
            f"{b['best_days']} | {fmt(b['pnl_per_share'], 'c')} | {fmt(b['win_rate'], '%')} | {fmt(b['fees'], '$')} | "
            f"{fmt(b['max_drawdown'], '$')} | {fmt(b['peak_capital'], '$')} | "
            f"{', '.join(f'{k} {v:.0%}' for k, v in b['exit_mix'].items())} |"
        )
    (run / "report.md").write_text("\n".join(L) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

"""Full deadline experiment: features -> labels -> walk-forward (10/20/30) -> backtests -> Markdown report.

uv run python scripts/run_all.py [--start 2026-09-22] [--end 2026-12-04] [--skip-build] [--run-id NAME]
Output: data/runs/<run_id>/report.md (+ charts, per-window folders with predictions, folds, backtests).
"""

from __future__ import annotations

import argparse
import shutil
from datetime import datetime
from pathlib import Path

import polars as pl

from pmedge.backtest.engine import run_backtest, save_run
from pmedge.config import load_settings
from pmedge.features.build import build_features, missing_inputs
from pmedge.labels.triple_barrier import build_labels, label_summary
from pmedge.model.walkforward import run_walkforward
from pmedge.report.metrics import compute, prediction_metrics
from pmedge.report.render import equity_chart, folds_summary, metrics_table, write_json
from pmedge.store.io import available_days, write_day
from pmedge.timeutil import trading_days

FILLS = (1.0, 0.5, 0.25)


def build_inputs(cfg, root: Path, start: str, end: str) -> list:
    days = []
    for d in trading_days(start, end):
        miss = missing_inputs(root, d)
        if miss:
            print(f"skip {d}: missing {miss}")
            continue
        write_day(root, "features", d, build_features(cfg, d, root))
        build_labels(cfg, d, root)
        days.append(d)
    print(f"built features + labels for {len(days)} days")
    return days


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config")
    ap.add_argument("--start")
    ap.add_argument("--end")
    ap.add_argument("--windows", type=int, nargs="*")
    ap.add_argument("--skip-build", action="store_true")
    ap.add_argument("--run-id", default=datetime.now().strftime("full_%Y%m%d_%H%M"))
    a = ap.parse_args()
    cfg = load_settings(a.config)
    root = cfg.data.root_path
    start, end = a.start or cfg.data.history_start, a.end or cfg.data.history_end
    run = root / "runs" / a.run_id
    run.mkdir(parents=True, exist_ok=True)
    cfg.dump_json(run / "config.json")

    if not a.skip_build:
        build_inputs(cfg, root, start, end)
    days = [
        d
        for d in trading_days(start, end)
        if d in set(available_days(root, "features")) & set(available_days(root, "labels"))
    ]
    labels = pl.concat([pl.read_parquet(root / "parquet" / "labels" / f"{d}.parquet") for d in days])
    bankroll = cfg.trading.bankroll
    windows = a.windows or cfg.model.window_sweep
    thr = cfg.trading.entry_threshold
    old = cfg.grid.old_book_report_s

    results: dict = {"days": [str(d) for d in days], "windows": {}}
    main_cols, fill_cols, age_cols, equity_curves, pred_sections, fold_sections = {}, {}, {}, {}, [], []
    for w in windows:
        wdir = run / f"w{w}"
        wcfg = cfg.with_overrides(**{"model.train_window_days": w})
        preds, folds = run_walkforward(wcfg, root, w, out_dir=wdir, days=days)
        if not len(preds):
            print(f"window {w}: no test days")
            continue
        test_days = sorted({d for t in folds["test"] for d in t.split(",")})
        wres = {"test_days": test_days, "fill": {}, "book_age": {}}
        for ff in FILLS:
            c = wcfg.with_overrides(**{"trading.fill_fraction": ff})
            r = run_backtest(c, preds, root)
            save_run(r, c, wdir / f"bt_fill{ff}")
            m = compute(r.trade_log, r.equity_daily, bankroll)
            wres["fill"][ff] = m
            fill_cols[f"w{w} fill {ff}"] = m
            if ff == 1.0:
                main_cols[f"{w}-day window"] = m
                equity_curves[f"{w}-day window"] = r.equity_daily
                skip = (
                    r.decisions.group_by("skip_reason").len().sort("len", descending=True)
                    if len(r.decisions)
                    else None
                )
                wres["skip_reasons"] = skip.to_dicts() if skip is not None else []
                trades = r.trade_log
                if len(trades):
                    young = trades.filter(pl.col("entry_book_age_s") <= old)
                    wres["lots_on_old_books"] = int(
                        trades.filter(pl.col("entry_book_age_s") > old)["lot_id"].n_unique()
                    )
                    wres["pnl_old_books"] = float(
                        trades.filter(pl.col("entry_book_age_s") > old)["pnl"].sum()
                    )
                    wres["pnl_young_books"] = float(young["pnl"].sum())
        r2 = run_backtest(wcfg, preds, root, max_book_age_s=old)
        save_run(r2, wcfg, wdir / "bt_fresh_books")
        m_all, m_fresh = wres["fill"][1.0], compute(r2.trade_log, r2.equity_daily, bankroll)
        wres["book_age"] = {"all": m_all, "fresh_only": m_fresh}
        age_cols[f"w{w} all books"] = m_all
        age_cols[f"w{w} books <= {old // 60} min"] = m_fresh
        # Oracle: perfect foresight of the label on the same test days. An upper bound on what any model
        # could earn under these trading rules, given the books we have.
        oracle = preds.with_columns(pl.col("label").cast(pl.Float64).alias("p_cal"))
        ro = run_backtest(wcfg, oracle, root)
        save_run(ro, wcfg, wdir / "bt_oracle")
        wres["oracle"] = compute(ro.trade_log, ro.equity_daily, bankroll)
        age_cols[f"w{w} oracle (perfect labels)"] = wres["oracle"]
        pm = prediction_metrics(preds, thr)
        wres["predictions"] = pm
        pred_sections.append((w, pm))
        fold_sections.append((w, folds, test_days))
        shutil.copy(wdir / "calibration.png", run / f"calibration_w{w}.png")
        results["windows"][w] = wres
        print(
            f"window {w}: net P&L {m_all['net_pnl']:.2f} over {len(test_days)} test days, {m_all['lots']} lots"
        )

    equity_chart(equity_curves, bankroll, run / "equity.png")
    write_json(run / "results.json", results)
    write_report(
        run, cfg, days, labels, main_cols, fill_cols, age_cols, pred_sections, fold_sections, results, root
    )
    print(f"report: {run / 'report.md'}")


def _auc_s(m: dict) -> str:
    a = m.get("auc_pooled")
    return "n/a" if a is None or a != a else f"{a:.3f}"


def df_to_md(df: pl.DataFrame) -> str:
    def cell(v):
        return f"{v:.3f}" if isinstance(v, float) else str(v)

    rows = ["| " + " | ".join(df.columns) + " |", "|" + "---|" * len(df.columns)]
    rows += ["| " + " | ".join(cell(v) for v in r) + " |" for r in df.iter_rows()]
    return "\n".join(rows)


def write_report(
    run, cfg, days, labels, main_cols, fill_cols, age_cols, pred_sections, fold_sections, results, root
):
    t = cfg.trading
    ls = label_summary(labels)
    L = []
    L.append("# pmedge backtest report: Polymarket AI-bubble market (June 30, 2027)\n")
    L.append(
        f"Generated {datetime.now():%Y-%m-%d %H:%M} local. Data {days[0]} to {days[-1]} ({len(days)} trading days). "
        "Polymarket books: Predexon trade-triggered snapshots. Stocks: Alpaca IEX midpoint each minute. "
        "Decision grid: 1 minute. All results are walk-forward test days only, after fees, vs a do-nothing baseline of $0.\n"
    )
    L.append("## Settings\n")
    L.append(
        f"Bankroll ${t.bankroll:,.0f}; profit target {100 * t.profit_per_share:.0f}¢/share after fees; stop {100 * t.stop_distance:.0f}¢ "
        f"below entry; entry threshold {t.entry_threshold}; Kelly fraction {t.kelly_fraction}; max {t.max_position_per_side} shares per side; "
        f"latency {t.latency_ms} ms; taker fee rate {t.fee_rate}; entries {cfg.session.session_start} to {cfg.session.last_entry} ET, "
        f"closing exit {cfg.session.exit_time} ET (merge vs sell). Calibration {cfg.model.calib_days} days, test {cfg.model.test_days} day, "
        f"rolling windows {', '.join(str(w) for w in cfg.model.window_sweep)}. Full config: `config.json`.\n"
    )
    L.append("## Headline (fill fraction 1.0)\n")
    L.append(metrics_table(main_cols) + "\n")
    L.append("![equity](equity.png)\n")
    L.append("## Fill fraction sensitivity\n")
    L.append(metrics_table(fill_cols) + "\n")
    L.append(
        f"## Book age: all decisions vs only books at most {cfg.grid.old_book_report_s // 60} minutes old\n"
    )
    L.append("Books exist only when someone trades, so a decision can rest on a book that is hours old.\n")
    L.append(metrics_table(age_cols) + "\n")
    L.append(
        "The oracle sets p_cal to the true label (1 or 0) and runs the same trading rules. Labels describe buying at "
        "the untouched best ask, while the backtest's own buys deplete that ask until the book next updates, so later "
        "oracle lots fill at worse prices than their label assumed and can still stop out. Take-profit sales also walk "
        "the bid book, so large lots can exit below the target. It is an upper bound on what these rules can earn from "
        "a perfect signal, not a guaranteed profit.\n"
    )
    L.append("## Labels (all days)\n")
    L.append(df_to_md(ls) + "\n")
    L.append("## Model, per window\n")
    for (w, folds, test_days), (_, pm) in zip(fold_sections, pred_sections, strict=True):
        L.append(
            f"### {w}-day rolling window ({len(test_days)} test days, {test_days[0]} to {test_days[-1]})\n"
        )
        L.append(folds_summary(folds) + "\n")
        for o, m in pm.items():
            L.append(
                f"- buy {o}: Brier {m['brier']:.4f} (base rate {m['brier_base_rate']:.4f}), pooled AUC {_auc_s(m)}; "
                f"{m['n_above_threshold']} minutes at p_cal >= {cfg.trading.entry_threshold}, precision there "
                f"{'n/a' if m['precision_at_threshold'] != m['precision_at_threshold'] else f'{100 * m["precision_at_threshold"]:.1f}%'}"
            )
        sk = results["windows"][w].get("skip_reasons", [])
        if sk:
            L.append(
                "- Decision outcomes (fill 1.0): "
                + ", ".join(f"{d['skip_reason'] or 'bought'} {d['len']:,}" for d in sk)
            )
        L.append(f"\n![calibration](calibration_w{w}.png)\n")
    cov = root / "reports" / "coverage.md"
    if cov.exists():
        L.append("## Data coverage\n")
        L.append(cov.read_text(encoding="utf-8") + "\n")
    for p in sorted((root / "reports").glob("live_vs_predexon_*.md")) if (root / "reports").exists() else []:
        L.append("## Live book vs Predexon\n")
        L.append(p.read_text(encoding="utf-8") + "\n")
    (run / "report.md").write_text("\n".join(L), encoding="utf-8")


if __name__ == "__main__":
    main()

"""Taker vs maker vs combined (pick one each minute), for several profit targets, model and perfect foresight.

uv run python scripts/run_combined.py [--targets 0.0025 0.005 0.01] [--window 10] [--credit proportional]
    [--run-id NAME]

Only pmdata days (every book change) that have maker labels. Per target:
- taker labels are rebuilt at that target (table labels_t<target in hundredths of a cent>, e.g. labels_t50 = 0.5c);
- maker labels: a resting sell must sit at least one tick (1c) above entry, so every target up to 1c gives the
  same maker exit (entry + 1c) and the same maker labels (table maker_labels / maker_labels_none);
- one walk-forward per label set (same window and folds), then three backtests on the same test days:
  taker only (backtest.engine), maker only and combined (backtest.maker_engine, taker_predictions=...),
  each with the model and with perfect foresight (p = the label).
Writes data/runs/<run_id>/report.md.
"""

from __future__ import annotations

import argparse
from datetime import datetime

import polars as pl

from pmedge.backtest.engine import run_backtest
from pmedge.backtest.maker_engine import run_maker_backtest
from pmedge.config import load_settings
from pmedge.labels.triple_barrier import label_day, load_replay
from pmedge.model.walkforward import run_walkforward
from pmedge.report.metrics import capital_stats, compute, prediction_metrics
from pmedge.report.render import write_json
from pmedge.store.io import available_days, write_day
from pmedge.timeutil import et_date

MAKER_TABLE = {"proportional": "maker_labels", "none": "maker_labels_none"}


def _oracle(preds: pl.DataFrame) -> pl.DataFrame:
    return preds.with_columns(pl.col("label").fill_null(0).cast(pl.Float64).alias("p_cal"))


def _row(name, kind, signal, r, bankroll) -> dict:
    m = compute(r.trade_log, r.equity_daily, bankroll)
    c = capital_stats(r.trade_log)
    tl = r.trade_log
    return {
        "target": name,
        "strategy": kind,
        "signal": signal,
        "net_pnl": m["net_pnl"],
        "lots": m["lots"],
        "days_traded": m["days_traded"],
        "hit_rate": m["hit_rate"],
        "peak_capital": c["peak_capital"],
        "return_on_peak": c["return_on_peak"],
        "pnl_per_dollar": c["pnl_per_dollar"],
        "max_dd": m["max_drawdown"],
        "fees": m["fees"],
        "stops": int((tl["exit_reason"] == "stop").sum()) if len(tl) else 0,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config")
    ap.add_argument("--targets", type=float, nargs="*", default=[0.0025, 0.005, 0.01])
    ap.add_argument("--window", type=int, default=10)
    ap.add_argument("--credit", default="proportional", choices=list(MAKER_TABLE))
    ap.add_argument("--run-id", default=datetime.now().strftime("combined_%Y%m%d_%H%M"))
    a = ap.parse_args()
    base = load_settings(a.config).with_overrides(**{"model.train_window_days": a.window})
    root = base.data.root_path
    run = root / "runs" / a.run_id
    run.mkdir(parents=True, exist_ok=True)
    base.dump_json(run / "config.json")
    mtable = MAKER_TABLE[a.credit]
    days = sorted(set(available_days(root, "features")) & set(available_days(root, mtable)))
    bankroll = base.trading.bankroll

    mpreds, _ = run_walkforward(
        base, root, a.window, out_dir=run / "maker_wf", days=days, labels_table=mtable
    )
    test_days = sorted({et_date(t) for t in mpreds["ts"].to_list()})
    rows, pred_info = [], {}
    for tgt in a.targets:
        name = f"{100 * tgt:g}c"
        cfg = base.with_overrides(**{"trading.profit_per_share": tgt})
        table = f"labels_t{round(tgt * 10000)}"
        for d in days:
            write_day(root, table, d, label_day(load_replay(root, d), cfg, d))
        tpreds, _ = run_walkforward(
            cfg, root, a.window, out_dir=run / f"taker_wf_{table}", days=days, labels_table=table
        )
        tpreds = tpreds.filter(pl.col("ts").map_elements(et_date, return_dtype=pl.Date).is_in(test_days))
        pred_info[name] = {
            "taker": prediction_metrics(tpreds, cfg.trading.entry_threshold),
            "taker_label_rate": float(tpreds["label"].mean()),
        }
        for signal, tp, mp in (
            ("model", tpreds, mpreds),
            ("perfect foresight", _oracle(tpreds), _oracle(mpreds)),
        ):
            hold = signal != "model"
            r = run_backtest(cfg, tp, root, days=test_days)
            rows.append(_row(name, "taker only", signal, r, bankroll))
            r, _ = run_maker_backtest(cfg, mp, root, days=test_days, cancel_credit=a.credit, hold_bids=hold)
            rows.append(_row(name, "maker only", signal, r, bankroll))
            r, _ = run_maker_backtest(
                cfg, mp, root, days=test_days, cancel_credit=a.credit, hold_bids=hold, taker_predictions=tp
            )
            rows.append(_row(name, "combined", signal, r, bankroll))
            print(rows[-3:])
    df = pl.DataFrame(rows)
    df.write_csv(run / "results.csv")
    write_json(
        run / "results.json",
        {"rows": rows, "predictions": pred_info, "test_days": [str(d) for d in test_days]},
    )
    write_report(run, base, a, days, test_days, df, pred_info)
    print(f"report: {run / 'report.md'}")


def _fmt(v, kind):
    if v is None or v != v:
        return "n/a"
    if kind == "$":
        return f"${v:,.2f}"
    if kind == "%":
        return f"{100 * v:.1f}%"
    return str(v)


def write_report(run, cfg, a, days, test_days, df, pred_info) -> None:
    t = cfg.trading
    L = ["# Taker, maker and combined, by profit target\n"]
    L.append(
        f"Generated {datetime.now():%Y-%m-%d %H:%M} local. pmdata days {days[0]} to {days[-1]}; walk-forward "
        f"{a.window}-day window, {len(test_days)} test days ({test_days[0]} to {test_days[-1]}). Bankroll "
        f"${t.bankroll:,.0f}, stop {100 * t.stop_distance:.0f}c, Kelly fraction {t.kelly_fraction}, max "
        f"{t.max_position_per_side} shares per side, maker cancel rule: {a.credit}.\n"
    )
    L.append(
        "- **Taker only**: buy at the ask when the taker model says so; sell into the bids once the bid clears entry "
        "+ both taker fees + the target.\n"
        "- **Maker only**: rest a bid at the best bid; once filled, rest a sell at entry + the target, rounded up to "
        f"the {100 * cfg.market.tick_size:g}c tick, no fee.\n"
        "- **Combined**: each minute and side, take whichever is tradable with the larger Kelly fraction; a taker "
        "buy cancels the resting bid. Both kinds share the 6c stop and the closing exit.\n"
        f"- **Tick size**: {100 * cfg.market.tick_size:g}c. With a 1c tick a resting sell cannot sit less than 1c "
        "above entry, so targets under 1c change only the taker side; with a finer tick the maker exit follows the "
        "target too (the maker entry labels stay the ones built at 1c).\n"
        "- **Peak capital**: the most money tied up in open positions at any moment (entry price x shares). Return on "
        "peak = net P&L / peak capital. P&L per $ = net P&L / everything bought.\n"
    )
    cols = [
        ("strategy", None),
        ("net_pnl", "$"),
        ("lots", None),
        ("days_traded", None),
        ("hit_rate", "%"),
        ("stops", None),
        ("peak_capital", "$"),
        ("return_on_peak", "%"),
        ("pnl_per_dollar", "%"),
        ("max_dd", "$"),
        ("fees", "$"),
    ]
    head = [
        "Strategy",
        "Net P&L",
        "Lots",
        "Days traded",
        "Hit rate",
        "Stops",
        "Peak capital",
        "Return on peak",
        "P&L per $ bought",
        "Max drawdown",
        "Fees",
    ]
    for signal in ("model", "perfect foresight"):
        L.append(f"## {signal.capitalize()}\n")
        for tgt in df["target"].unique(maintain_order=True):
            sub = df.filter((pl.col("target") == tgt) & (pl.col("signal") == signal))
            L.append(f"### Target {tgt} a share\n")
            L.append("| " + " | ".join(head) + " |\n|" + "---|" * len(head))
            for r in sub.iter_rows(named=True):
                L.append("| " + " | ".join(_fmt(r[c], k) for c, k in cols) + " |")
            L.append("")
    L.append("## Taker model quality on the test days\n")
    for tgt, info in pred_info.items():
        parts = []
        for o, m in info["taker"].items():
            auc = m["auc_pooled"]
            parts.append(
                f"{o} AUC {'n/a' if auc != auc else f'{auc:.3f}'}, base rate {100 * m['base_rate']:.1f}%"
            )
        L.append(f"- {tgt}: " + "; ".join(parts))
    (run / "report.md").write_text("\n".join(L) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

"""Taker threshold sweep with fixed-size entries (Kelly off), on pmdata days. Changes no default.

uv run python scripts/threshold_sweep.py [--targets 0.01 0.02 0.03] [--stop 0.06] [--window 10]
    [--thresholds 0.05 0.1 0.15 0.2 0.3 0.4 0.5 0.6] [--sizes 10 50] [--run-id NAME]

Per target: taker labels at that target (table labels_t<hundredths of a cent>), one walk-forward, then a backtest
per (entry threshold, fixed size): buy `size` shares at the ask every minute the calibrated probability is at least
the threshold (still capped by the ask size and the 400-share position limit), taker exits as usual.
Break-even win rate per lot = L / (W + L), W = the target, L = entry - stop + both taker fees (loss_per_share).
Ranking check: win rate among the test minutes the model ranks highest (by p_raw) vs the base rate.
Writes data/runs/<run_id>/report.md.
"""

from __future__ import annotations

import argparse
from datetime import datetime

import numpy as np
import polars as pl

from pmedge.backtest.engine import run_backtest
from pmedge.backtest.sizing import loss_per_share
from pmedge.config import load_settings
from pmedge.labels.triple_barrier import label_day, load_replay
from pmedge.model.walkforward import run_walkforward
from pmedge.report.metrics import capital_stats, compute, prediction_metrics
from pmedge.store.io import available_days, table_path, write_day
from pmedge.timeutil import et_date

TOPS = (0.001, 0.005, 0.01, 0.05, 0.10)


def ranking(preds: pl.DataFrame) -> list[dict]:
    rows = []
    for o in ("yes", "no"):
        sub = preds.filter((pl.col("outcome") == o) & pl.col("label").is_not_null()).sort(
            "p_raw", descending=True
        )
        y = sub["label"].to_numpy().astype(float)
        if not len(y):
            continue
        r = {"outcome": o, "minutes": len(y), "base_rate": float(y.mean())}
        for q in TOPS:
            k = max(1, int(round(q * len(y))))
            r[f"top {100 * q:g}%"] = float(y[:k].mean())
        win_days = (
            sub.filter(pl.col("label") == 1)
            .select(pl.col("ts").map_elements(et_date, return_dtype=pl.Date))
            .unique()
            .height
        )
        r["days with a win"] = win_days
        rows.append(r)
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config")
    ap.add_argument("--targets", type=float, nargs="*", default=[0.01, 0.02, 0.03])
    ap.add_argument("--stop", type=float, default=0.06)
    ap.add_argument("--window", type=int, default=10)
    ap.add_argument("--thresholds", type=float, nargs="*", default=[0.05, 0.1, 0.15, 0.2, 0.3, 0.4, 0.5, 0.6])
    ap.add_argument("--sizes", type=int, nargs="*", default=[10, 50])
    ap.add_argument("--run-id", default=datetime.now().strftime("thresholds_%Y%m%d_%H%M"))
    a = ap.parse_args()
    base = load_settings(a.config).with_overrides(
        **{"model.train_window_days": a.window, "trading.stop_distance": a.stop}
    )
    root = base.data.root_path
    run = root / "runs" / a.run_id
    run.mkdir(parents=True, exist_ok=True)
    days = sorted(set(available_days(root, "features")) & set(available_days(root, "pm_book_events")))
    days = [d for d in days if d in set(available_days(root, "labels"))]
    out, rank_rows, pm_rows = [], [], []
    for tgt in a.targets:
        name = f"{100 * tgt:g}c"
        cfg = base.with_overrides(**{"trading.profit_per_share": tgt})
        table = f"labels_t{round(tgt * 10000)}" + (
            "" if abs(a.stop - 0.06) < 1e-9 else f"_s{round(a.stop * 100)}"
        )
        for d in days:
            if not table_path(root, table, d).exists():
                write_day(root, table, d, label_day(load_replay(root, d), cfg, d))
        preds, _ = run_walkforward(
            cfg, root, a.window, out_dir=run / f"wf_{table}", days=days, labels_table=table
        )
        test_days = sorted({et_date(t) for t in preds["ts"].to_list()})
        for r in ranking(preds):
            rank_rows.append({"target": name, **r})
        for o, m in prediction_metrics(preds, 0.5).items():
            pm_rows.append({"target": name, "outcome": o, "auc": m["auc_pooled"], "brier": m["brier"],
                            "brier_base": m["brier_base_rate"]})  # fmt: skip
        for size in a.sizes:
            for thr in a.thresholds:
                c = cfg.with_overrides(**{"trading.entry_threshold": thr, "trading.fixed_shares": size})
                r = run_backtest(c, preds, root, days=test_days)
                m = compute(r.trade_log, r.equity_daily, c.trading.bankroll)
                cap = capital_stats(r.trade_log)
                lt = (
                    r.trade_log.group_by("lot_id").agg(pl.col("entry_px").first())
                    if len(r.trade_log)
                    else None
                )
                be = None
                if lt is not None and len(lt):
                    lps = [
                        loss_per_share(e, max(round(e - a.stop, 2), 0.0), c.trading.fee_rate)
                        for e in lt["entry_px"]
                    ]
                    be = float(np.mean([L / (L + tgt) for L in lps]))
                days_traded = (
                    r.trade_log.select(pl.col("entry_ts").map_elements(et_date, return_dtype=pl.Date))
                    .unique()
                    .height
                    if len(r.trade_log)
                    else 0
                )
                out.append(
                    {
                        "target": name,
                        "size": size,
                        "threshold": thr,
                        "lots": m["lots"],
                        "days_traded": days_traded,
                        "win_rate": m["win_rate"] if m["lots"] else None,
                        "breakeven_win_rate": be,
                        "net_pnl": m["net_pnl"],
                        "pnl_per_share": m["pnl_per_share"] if m["lots"] else None,
                        "fees": m["fees"],
                        "peak_capital": cap["peak_capital"],
                        "stops": int((r.trade_log["exit_reason"] == "stop").sum()) if len(r.trade_log) else 0,
                    }
                )
                print(out[-1])
    write_report(
        run, base, a, days, test_days, pl.DataFrame(out), pl.DataFrame(rank_rows), pl.DataFrame(pm_rows)
    )
    print(f"report: {run / 'report.md'}")


def _f(v, kind=None):
    if v is None or (isinstance(v, float) and v != v):
        return "n/a"
    if kind == "$":
        return f"${v:,.2f}"
    if kind == "%":
        return f"{100 * v:.1f}%"
    if kind == "c":
        return f"{100 * v:.2f}¢"
    return f"{v:g}" if isinstance(v, float) else str(v)


def write_report(run, cfg, a, days, test_days, df, rank, pm) -> None:
    L = ["# Taker threshold sweep (fixed size, Kelly off)\n"]
    L.append(
        f"pmdata days {days[0]} to {days[-1]}; walk-forward {a.window}-day window, {len(test_days)} test days "
        f"({test_days[0]} to {test_days[-1]}). Stop {100 * a.stop:.0f}¢. Each minute the calibrated probability is "
        "at least the threshold, buy the fixed size at the ask (capped by the shown ask and 400 shares per side); "
        "exits as in the main backtest. Win rate = share of lots with positive P&L; break-even = the win rate "
        "these lots needed, L / (W + L) with W the target and L the stop distance plus both taker fees. Defaults "
        "are unchanged.\n"
    )
    cols = [("threshold", None), ("lots", None), ("days_traded", None), ("win_rate", "%"),
            ("breakeven_win_rate", "%"), ("net_pnl", "$"), ("pnl_per_share", "c"), ("stops", None),
            ("peak_capital", "$"), ("fees", "$")]  # fmt: skip
    head = ["Threshold", "Lots", "Days traded", "Win rate", "Break-even win rate", "Net P&L", "P&L per share",
            "Stops", "Peak capital", "Fees"]  # fmt: skip
    for tgt in df["target"].unique(maintain_order=True):
        for size in df["size"].unique(maintain_order=True):
            sub = df.filter((pl.col("target") == tgt) & (pl.col("size") == size))
            L.append(f"## Target {tgt}, {size} shares per entry\n")
            L.append("| " + " | ".join(head) + " |\n|" + "---|" * len(head))
            for r in sub.iter_rows(named=True):
                L.append("| " + " | ".join(_f(r[c], k) for c, k in cols) + " |")
            L.append("")
    L.append("## Does the model rank minutes at all?\n")
    L.append(
        "Win rate (label = 1) among the test minutes with the highest raw model score, against the base rate for all "
        "test minutes. A model with ranking skill shows top rates well above the base rate.\n"
    )
    rc = [c for c in rank.columns]
    L.append("| " + " | ".join(rc) + " |\n|" + "---|" * len(rc))
    for r in rank.iter_rows(named=True):
        L.append(
            "| "
            + " | ".join(_f(r[c], "%" if c.startswith("top") or c == "base_rate" else None) for c in rc)
            + " |"
        )
    L.append("")
    L.append("| target | outcome | AUC | Brier | Brier (base rate) |\n|---|---|---|---|---|")
    for r in pm.iter_rows(named=True):
        L.append(
            f"| {r['target']} | {r['outcome']} | {_f(r['auc'])} | {r['brier']:.4f} | {r['brier_base']:.4f} |"
        )
    (run / "report.md").write_text("\n".join(L) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

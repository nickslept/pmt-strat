"""Markdown report with charts for one full experiment (all windows, fill fractions, book-age split)."""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import polars as pl

from pmedge.report.metrics import EXIT_REASONS


def _f(x, kind="num"):
    if x is None or (isinstance(x, float) and (math.isnan(x) or math.isinf(x))):
        return "n/a"
    if kind == "usd":
        return f"${x:,.2f}"
    if kind == "pct":
        return f"{100 * x:.1f}%"
    if kind == "c":
        return f"{100 * x:.2f}¢"
    if kind == "int":
        return f"{int(x):,}"
    return f"{x:.2f}"


METRIC_ROWS = [
    ("Net P&L", "net_pnl", "usd"),
    ("P&L per share", "pnl_per_share", "c"),
    ("Lots", "lots", "int"),
    ("Days traded / test days", None, None),
    ("Max drawdown", "max_drawdown", "usd"),
    ("Max drawdown %", "max_drawdown_pct", "pct"),
    ("Sharpe (annualised)", "sharpe_annual", "num"),
    ("Sortino (annualised)", "sortino_annual", "num"),
    ("Calmar", "calmar", "num"),
    ("Hit rate (take-profit)", "hit_rate", "pct"),
    ("Win rate (P&L > 0)", "win_rate", "pct"),
    ("Average win", "avg_win", "usd"),
    ("Average loss", "avg_loss", "usd"),
    ("Profit factor", "profit_factor", "num"),
    ("Expectancy per lot", "expectancy", "usd"),
    ("Shares traded per day", "shares_per_day", "num"),
    ("Exposure (avg, share of bankroll)", "exposure", "pct"),
    ("Fees paid", "fees", "usd"),
]


def metrics_table(cols: dict[str, dict]) -> str:
    names = list(cols)
    out = ["| Metric | " + " | ".join(names) + " |", "|---|" + "---|" * len(names)]
    for label, key, kind in METRIC_ROWS:
        if key is None:
            vals = [f"{m['days_traded']} / {m['test_days']}" for m in cols.values()]
        else:
            vals = [_f(m.get(key), kind) for m in cols.values()]
        out.append(f"| {label} | " + " | ".join(vals) + " |")
    for r in EXIT_REASONS:
        out.append(
            f"| Exit mix: {r} | " + " | ".join(_f(m["exit_mix"][r], "pct") for m in cols.values()) + " |"
        )
    return "\n".join(out)


def equity_chart(equity_by_name: dict[str, pl.DataFrame], bankroll: float, path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, (a1, a2) = plt.subplots(2, 1, figsize=(9, 6), sharex=True, gridspec_kw={"height_ratios": [2, 1]})
    for name, eq in equity_by_name.items():
        if not len(eq):
            continue
        eq = eq.sort("date")
        d = eq["date"].to_list()
        e = eq["equity"].to_numpy()
        a1.plot(d, e, label=name, lw=1.6)
        peak = np.maximum.accumulate(np.concatenate([[bankroll], e]))[1:]
        a2.plot(d, 100 * (e - peak) / peak, lw=1.2)
    a1.axhline(bankroll, color="#999", lw=0.8, ls="--")
    a1.set_ylabel("Equity ($)")
    a1.set_title("Walk-forward test days, after fees")
    a1.legend(fontsize=8)
    a2.set_ylabel("Drawdown (%)")
    fig.autofmt_xdate()
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)


def folds_summary(folds: pl.DataFrame) -> str:
    if not len(folds):
        return "_no folds_"
    s = (
        folds.group_by("outcome")
        .agg(
            pl.len().alias("test_days"),
            pl.col("brier_cal").mean(),
            pl.col("brier_base").mean(),
            pl.col("auc").mean(),
            (pl.col("pos_test").sum() / pl.col("n_test").sum()).alias("test_base_rate"),
            pl.col("max_p_cal").max(),
        )
        .sort("outcome", descending=True)
    )
    out = [
        "| Outcome | Test days | Brier (calibrated) | Brier (base rate) | AUC | Test base rate | Max p_cal |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in s.iter_rows(named=True):
        out.append(
            f"| buy {r['outcome']} | {r['test_days']} | {r['brier_cal']:.4f} | {r['brier_base']:.4f} | "
            f"{_f(r['auc'])} | {_f(r['test_base_rate'], 'pct')} | {_f(r['max_p_cal'])} |"
        )
    return "\n".join(out)


def write_json(path: Path, obj) -> None:
    def clean(o):
        if isinstance(o, float) and (math.isnan(o) or math.isinf(o)):
            return None
        if isinstance(o, dict):
            return {k: clean(v) for k, v in o.items()}
        if isinstance(o, list):
            return [clean(v) for v in o]
        return o

    path.write_text(json.dumps(clean(obj), indent=2, default=str))

"""Maker (resting order) experiment: maker labels -> walk-forward P(win | filled) -> queue-based maker backtest.

uv run python scripts/run_maker.py [--run-id NAME] [--windows 10 20 30] [--credits proportional none]
Needs features and maker_labels (scripts/build_maker_labels or labels.maker.build_maker_labels) for the pmdata days.
Output: data/runs/<run_id>/report.md (+ per credit/window folders).
"""

from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path

import polars as pl

from pmedge.backtest.engine import save_run
from pmedge.backtest.maker_engine import run_maker_backtest
from pmedge.config import load_settings
from pmedge.fees import fee_per_share
from pmedge.labels.maker import MARKOUTS_MIN, maker_summary
from pmedge.model.walkforward import run_walkforward
from pmedge.report.metrics import compute, prediction_metrics
from pmedge.report.render import equity_chart, metrics_table, write_json
from pmedge.store.io import available_days, read_days

CAPS = (10, 25, 50, 100, 400)
TABLE = {"proportional": "maker_labels", "none": "maker_labels_none"}
CREDIT_TEXT = {
    "proportional": "cancels spread evenly through the queue (we move up by our share of each cancel)",
    "none": "cancels never move us up (worst case)",
}


def df_to_md(df: pl.DataFrame) -> str:
    def cell(v):
        return f"{v:.3f}" if isinstance(v, float) else str(v)

    rows = ["| " + " | ".join(df.columns) + " |", "|" + "---|" * len(df.columns)]
    rows += ["| " + " | ".join(cell(v) for v in r) + " |" for r in df.iter_rows()]
    return "\n".join(rows)


def markouts(fills: pl.DataFrame) -> pl.DataFrame | None:
    if not len(fills):
        return None
    return (
        fills.group_by("outcome")
        .agg(
            pl.len().alias("fills"),
            pl.col("shares").sum().alias("shares"),
            *[(100 * pl.col(f"mark_{m}m")).mean().alias(f"markout_{m}m_c") for m in MARKOUTS_MIN],
        )
        .sort("outcome", descending=True)
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config")
    ap.add_argument("--windows", type=int, nargs="*")
    ap.add_argument("--credits", nargs="*", default=["proportional", "none"])
    ap.add_argument("--run-id", default=datetime.now().strftime("maker_%Y%m%d_%H%M"))
    a = ap.parse_args()
    cfg = load_settings(a.config)
    root = cfg.data.root_path
    run = root / "runs" / a.run_id
    run.mkdir(parents=True, exist_ok=True)
    cfg.dump_json(run / "config.json")
    windows = a.windows or cfg.model.window_sweep
    bankroll, thr = cfg.trading.bankroll, cfg.trading.entry_threshold
    results: dict = {"credits": {}}
    sections = []
    for credit in a.credits:
        table = TABLE[credit]
        days = sorted(set(available_days(root, "features")) & set(available_days(root, table)))
        labels = read_days(root, table, days)
        cols, curves, per_window, caps = {}, {}, [], []
        cres = {"days": [str(d) for d in days], "windows": {}}
        for w in windows:
            wdir = run / credit / f"w{w}"
            wcfg = cfg.with_overrides(**{"model.train_window_days": w})
            preds, folds = run_walkforward(wcfg, root, w, out_dir=wdir, days=days, labels_table=table)
            if not len(preds):
                continue
            test_days = sorted({d for t in folds["test"] for d in t.split(",")})
            r, fills = run_maker_backtest(wcfg, preds, root, cancel_credit=credit)
            save_run(r, wcfg, wdir / "bt")
            fills.write_parquet(wdir / "bt" / "fills.parquet")
            m = compute(r.trade_log, r.equity_daily, bankroll)
            cols[f"{w}-day window"] = m
            curves[f"{credit} {w}-day"] = r.equity_daily
            oracle = preds.with_columns(pl.col("label").fill_null(0).cast(pl.Float64).alias("p_cal"))
            ro, ofills = run_maker_backtest(wcfg, oracle, root, cancel_credit=credit, hold_bids=True)
            save_run(ro, wcfg, wdir / "bt_oracle")
            mo = compute(ro.trade_log, ro.equity_daily, bankroll)
            cols[f"{w}-day oracle"] = mo
            pm = prediction_metrics(preds, thr)
            actions = r.decisions.group_by("action", "reason").len().sort("len", descending=True)
            pmax = preds.group_by("outcome").agg(pl.col("p_cal").max().alias("max_p_cal"))
            per_window.append(
                (w, test_days, pm, actions, pmax, markouts(fills), markouts(ofills), ro.trade_log)
            )
            if w == windows[0]:
                for cap in CAPS:
                    cc = wcfg.with_overrides(**{"trading.max_position_per_side": cap})
                    rc, _ = run_maker_backtest(cc, oracle, root, cancel_credit=credit, hold_bids=True)
                    mc = compute(rc.trade_log, rc.equity_daily, bankroll)
                    caps.append(
                        {
                            "max shares per side": cap,
                            "net P&L": mc["net_pnl"],
                            "lots": mc["lots"],
                            "shares per day": mc["shares_per_day"],
                        }
                    )
            cres["windows"][w] = {"test_days": test_days, "model": m, "oracle": mo, "predictions": pm}
            print(
                f"{credit} w{w}: net {m['net_pnl']:.2f} ({m['lots']} lots), oracle {mo['net_pnl']:.2f} ({mo['lots']} lots)"
            )
        results["credits"][credit] = cres
        sections.append((credit, days, labels, cols, per_window, caps, windows[0]))
        equity_chart(curves, bankroll, run / f"equity_{credit}.png")
    write_json(run / "results.json", results)
    write_report(run, cfg, sections)
    print(f"report: {run / 'report.md'}")


def write_report(run: Path, cfg, sections) -> None:
    t = cfg.trading
    e = 0.75  # typical entry price, for the break-even line
    loss = t.stop_distance + fee_per_share(e - t.stop_distance, t.fee_rate)
    be = loss / (loss + t.profit_per_share)
    L = ["# Maker (resting order) backtest\n"]
    L.append(
        f"Generated {datetime.now():%Y-%m-%d %H:%M} local. Polymarket books: pmdata.dev (every book change). "
        "Trades: Polymarket Data API. Walk-forward test days only, after fees, vs $0 for doing nothing.\n"
    )
    L.append("## Rules\n")
    L.append(
        f"- Every minute from {cfg.session.session_start} to {cfg.session.last_entry} ET, for Yes and No, the model gives "
        "P(win | our bid fills). If it is at least the entry threshold and Kelly is positive, we bid at the best bid "
        f"(after {t.latency_ms} ms latency). The bid keeps its queue place while the best bid stays put; when the best bid "
        "moves we cancel and rebid at the back of the new queue. Bids are cancelled at the last entry time.\n"
        f"- A filled piece (partial fills allowed) gets a resting sell at entry + {100 * t.profit_per_share:.0f}¢ "
        f"(back of that queue, no fee) and a taker stop {100 * t.stop_distance:.0f}¢ below entry (sells into the bids, "
        f"taker fee). At {cfg.session.exit_time} ET resting sells are cancelled and the usual merge-vs-sell exit runs.\n"
        "- Queue model: our order joins the back of the queue at its price. Trades at our price use up the shares ahead "
        "of us first, then fill us. A trade through our price, or the other side of the book reaching our price, fills "
        "us fully. Our orders never change the real book.\n"
        "- Maker fee: zero. Polymarket's fee page (docs.polymarket.com/trading/fees) says makers are never charged; any "
        "maker rebate is left out, which is conservative.\n"
        f"- Sizing: fractional Kelly ({t.kelly_fraction}) with win = {100 * t.profit_per_share:.0f}¢ and loss = "
        f"{100 * t.stop_distance:.0f}¢ + taker fee, max {t.max_position_per_side} shares per side, minimum "
        f"{t.min_order_shares}. With these numbers Kelly is positive only above about {100 * be:.0f}% win given fill "
        f"(at a {e:.2f} entry), so the entry threshold {t.entry_threshold} rarely binds.\n"
        "- The oracle uses the true maker label (1-share probe placed that minute) as the probability, and keeps its "
        "bid resting while the best bid stays at that price (so a 1-minute label does not cancel it a minute later). "
        "It is a ceiling for these rules, not a guarantee: a larger order or a repriced bid can fill at a different "
        "time than the probe.\n"
    )
    for credit, days, labels, cols, per_window, caps, w0 in sections:
        L.append(f"## Cancel rule: {credit} ({CREDIT_TEXT[credit]})\n")
        L.append(f"{len(days)} days, {days[0]} to {days[-1]}.\n")
        L.append("### Maker labels (1-share bid each minute, all days)\n")
        L.append(df_to_md(maker_summary(labels)) + "\n")
        L.append(
            "Markout = mid price N minutes after our bid filled minus our fill price, in cents. Negative means the price "
            "tends to move against us right after we are filled (adverse selection).\n"
        )
        L.append("### Backtest\n")
        L.append(metrics_table(cols) + "\n")
        L.append(f"![equity](equity_{credit}.png)\n")
        if caps:
            L.append(f"### Oracle by position size ({w0}-day window test days)\n")
            L.append(
                "How much a perfect signal could earn as the position cap grows. Larger orders wait behind more of "
                "the queue and need more trading to fill, so profit stops growing quickly.\n"
            )
            L.append(df_to_md(pl.DataFrame(caps)) + "\n")
        for w, test_days, pm, actions, pmax, mk, omk, otl in per_window:
            L.append(f"### {w}-day window ({len(test_days)} test days, {test_days[0]} to {test_days[-1]})\n")
            for o, m in pm.items():
                auc = m["auc_pooled"]
                L.append(
                    f"- buy {o}, filled probes only: base rate {100 * m['base_rate']:.1f}%, Brier {m['brier']:.4f} "
                    f"(base {m['brier_base_rate']:.4f}), AUC {'n/a' if auc != auc else f'{auc:.3f}'}"
                )
            L.append(
                "- highest predicted P(win | fill): "
                + ", ".join(f"{o} {p:.2f}" for o, p in pmax.sort("outcome", descending=True).iter_rows())
            )
            L.append("\nDecisions (model):\n")
            L.append(df_to_md(actions) + "\n")
            if mk is not None:
                L.append("Fills and markouts (model):\n")
                L.append(df_to_md(mk) + "\n")
            if omk is not None:
                L.append("Fills and markouts (oracle):\n")
                L.append(df_to_md(omk) + "\n")
            if len(otl):
                L.append("Oracle exits:\n")
                L.append(
                    df_to_md(
                        otl.group_by("exit_reason")
                        .agg(pl.len().alias("rows"), pl.col("shares").sum(), pl.col("pnl").sum())
                        .sort("exit_reason")
                    )
                    + "\n"
                )
    (run / "report.md").write_text("\n".join(L), encoding="utf-8")


if __name__ == "__main__":
    main()

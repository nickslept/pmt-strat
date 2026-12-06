"""Strategy metrics from a trade log, daily equity and predictions (Design tab, Metrics table)."""

from __future__ import annotations

import math

import numpy as np
import polars as pl

EXIT_REASONS = ("take_profit", "stop", "eod_merge", "eod_sell")


def lots(trade_log: pl.DataFrame) -> pl.DataFrame:
    """One row per lot (partial-exit rows summed); exit_reason = the reason covering most shares."""
    if not len(trade_log):
        return pl.DataFrame(
            schema={"lot_id": pl.Int64, "pnl": pl.Float64, "shares": pl.Float64, "exit_reason": pl.String}
        )
    main = (
        trade_log.sort("shares", descending=True)
        .group_by("lot_id", maintain_order=True)
        .agg(pl.col("exit_reason").first(), pl.col("outcome").first())
    )
    tot = trade_log.group_by("lot_id").agg(
        pl.col("pnl").sum(), pl.col("shares").sum(), pl.col("entry_fee").sum(), pl.col("exit_fee").sum()
    )
    return tot.join(main, on="lot_id")


def max_drawdown(equity: np.ndarray, start: float) -> tuple[float, float]:
    """(max drawdown in $, in % of the running peak), including the starting bankroll as a peak."""
    if not len(equity):
        return 0.0, 0.0
    curve = np.concatenate([[start], equity])
    peak = np.maximum.accumulate(curve)
    dd = peak - curve
    i = int(dd.argmax())
    return float(dd[i]), float(dd[i] / peak[i]) if peak[i] > 0 else 0.0


def compute(trade_log: pl.DataFrame, equity_daily: pl.DataFrame, bankroll: float) -> dict:
    lt = lots(trade_log)
    pnl = lt["pnl"].to_numpy() if len(lt) else np.array([])
    n_days = len(equity_daily)
    eq = equity_daily.sort("date")["equity"].to_numpy() if n_days else np.array([])
    daily_pnl = equity_daily.sort("date")["pnl"].to_numpy() if n_days else np.array([])
    prev = np.concatenate([[bankroll], eq[:-1]]) if n_days else np.array([])
    rets = daily_pnl / prev if n_days else np.array([])
    dd_abs, dd_pct = max_drawdown(eq, bankroll)
    sd = rets.std(ddof=1) if len(rets) > 1 else float("nan")
    downside = rets[rets < 0]
    dsd = math.sqrt(float(np.mean(np.minimum(rets, 0) ** 2))) if len(rets) and len(downside) else float("nan")
    total_ret = float(daily_pnl.sum() / bankroll) if n_days else 0.0
    wins, losses = pnl[pnl > 0], pnl[pnl < 0]
    shares = float(lt["shares"].sum()) if len(lt) else 0.0
    exit_mix = {r: 0.0 for r in EXIT_REASONS}
    if len(lt):
        for r, c in lt["exit_reason"].value_counts().iter_rows():
            exit_mix[r] = c / len(lt)
    return {
        "test_days": n_days,
        "lots": len(lt),
        "net_pnl": float(pnl.sum()),
        "pnl_per_share": float(pnl.sum() / shares) if shares else float("nan"),
        "total_return": total_ret,
        "max_drawdown": dd_abs,
        "max_drawdown_pct": dd_pct,
        "sharpe_daily": float(rets.mean() / sd) if sd and not math.isnan(sd) and sd > 0 else float("nan"),
        "sharpe_annual": float(rets.mean() / sd * math.sqrt(252))
        if sd and not math.isnan(sd) and sd > 0
        else float("nan"),
        "sortino_annual": float(rets.mean() / dsd * math.sqrt(252))
        if dsd and not math.isnan(dsd) and dsd > 0
        else float("nan"),
        "calmar": float(total_ret / dd_pct) if dd_pct > 0 else float("nan"),
        "hit_rate": exit_mix["take_profit"] if len(lt) else float("nan"),
        "win_rate": float((pnl > 0).mean()) if len(pnl) else float("nan"),
        "avg_win": float(wins.mean()) if len(wins) else float("nan"),
        "avg_loss": float(losses.mean()) if len(losses) else float("nan"),
        "profit_factor": float(wins.sum() / -losses.sum())
        if len(losses) and losses.sum() < 0
        else float("nan"),
        "expectancy": float(pnl.mean()) if len(pnl) else float("nan"),
        "shares_per_day": shares / n_days if n_days else 0.0,
        "exposure": float(equity_daily["exposure"].mean()) if n_days else 0.0,
        "days_traded": int((equity_daily["n_trades"] > 0).sum()) if n_days else 0,
        "fees": float(lt["entry_fee"].sum() + lt["exit_fee"].sum()) if len(lt) else 0.0,
        "exit_mix": exit_mix,
    }


def prediction_metrics(preds: pl.DataFrame, threshold: float) -> dict:
    out = {}
    for o in ("yes", "no"):
        sub = preds.filter((pl.col("outcome") == o) & pl.col("label").is_not_null())
        if not len(sub):
            continue
        p, y = sub["p_cal"].to_numpy(), sub["label"].to_numpy()
        sel = p >= threshold
        out[o] = {
            "n": len(sub),
            "base_rate": float(y.mean()),
            "brier": float(np.mean((p - y) ** 2)),
            "brier_base_rate": float(np.mean((y.mean() - y) ** 2)),
            "auc_pooled": _auc(p, y),
            "n_above_threshold": int(sel.sum()),
            "precision_at_threshold": float(y[sel].mean()) if sel.any() else float("nan"),
        }
    return out


def _auc(p: np.ndarray, y: np.ndarray) -> float:
    if len(np.unique(y)) < 2:
        return float("nan")
    from sklearn.metrics import roc_auc_score

    return float(roc_auc_score(y, p))


def capital_stats(trade_log: pl.DataFrame) -> dict:
    """Money actually put to work: peak cost of open positions at any moment (entry price x shares, summed over
    open lots), total bought, and P&L as a return on the peak and per dollar bought."""
    if not len(trade_log):
        return {"peak_capital": 0.0, "total_bought": 0.0, "return_on_peak": None, "pnl_per_dollar": None}
    lt = trade_log.group_by("lot_id").agg(
        pl.col("entry_ts").first(),
        pl.col("exit_ts").max(),
        (pl.col("entry_px") * pl.col("shares")).sum().alias("cost"),
        pl.col("pnl").sum(),
    )
    ev = sorted(
        [(a, c) for a, c in zip(lt["entry_ts"], lt["cost"], strict=True)]
        + [(b, -c) for b, c in zip(lt["exit_ts"], lt["cost"], strict=True)]
    )
    cur = peak = 0.0
    for _, c in ev:
        cur += c
        peak = max(peak, cur)
    pnl, bought = float(lt["pnl"].sum()), float(lt["cost"].sum())
    return {
        "peak_capital": peak,
        "total_bought": bought,
        "return_on_peak": pnl / peak if peak else None,
        "pnl_per_dollar": pnl / bought if bought else None,
    }

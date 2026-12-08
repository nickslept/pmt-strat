"""Walk-forward regression of the Yes midpoint move over a horizon (labels/move.py).

Same folds as model/walkforward.py (make_folds): train on `window` days, calibrate on the next calib_days, test on
the next test_days. One XGBoost regressor per fold predicts move_<h>m from the feature table. The calibration
days fit a linear rescale (actual = a + b * raw, b clipped to [0, 1.5]), because a tree model on a noisy target
tends to over- or under-state moves; both raw and calibrated predictions are kept.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import numpy as np
import polars as pl
import xgboost as xgb

from pmedge.model.train import feature_columns
from pmedge.model.walkforward import _day_of, make_folds
from pmedge.store.io import read_days

LABEL_COLS_PREFIX = "move_"


def load_move_dataset(feat_root: Path, label_root: Path, days: list[date], horizon: int) -> pl.DataFrame:
    feats = read_days(feat_root, "features", days).filter(pl.col("is_valid"))
    labs = read_days(label_root, "move_labels", days)
    if not len(feats) or not len(labs):
        return pl.DataFrame()
    y = f"move_{horizon}m"
    labs = labs.select("ts", pl.col("mid").alias("label_mid"), pl.col(y).alias("label"))
    df = labs.join(feats, on="ts", how="inner").sort("ts")
    return df.with_columns(_day_of(df).alias("day"))


def fit_regressor(x: np.ndarray, y: np.ndarray, params: dict, objective: str, seed: int = 0):
    model = xgb.XGBRegressor(objective=objective, tree_method="hist", random_state=seed, n_jobs=4, **params)
    model.fit(x, y)
    return model


def linear_calibration(raw: np.ndarray, y: np.ndarray) -> tuple[float, float]:
    if len(raw) < 10 or np.std(raw) < 1e-12:
        return 0.0, 1.0
    b, a = np.polyfit(raw, y, 1)
    return float(a), float(np.clip(b, 0.0, 1.5))


def run_regression_walkforward(
    cfg,
    feat_root: Path,
    label_root: Path,
    days: list[date],
    horizon: int,
    window: int,
    objective: str = "reg:squarederror",
    clip: float | None = None,
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Returns (test predictions, per-fold table). Predictions: ts, day, pred_raw, pred_cal, label, fold_id.

    `clip` winsorizes training targets at +-clip (scoring always uses the true move)."""
    m = cfg.model
    data = load_move_dataset(feat_root, label_root, days, horizon)
    if not len(data):
        raise RuntimeError("no features / move labels")
    cols = feature_columns(data.drop("day", "label_mid"))
    folds = make_folds(days, window, m.window_mode, m.calib_days, m.test_days)
    params = m.xgb.model_dump()
    preds, rows = [], []
    for fold in folds:
        tr = data.filter(pl.col("day").is_in(list(fold.train)))
        ca = data.filter(pl.col("day").is_in(list(fold.calib)))
        te = data.filter(pl.col("day").is_in(list(fold.test)))
        if not len(te) or not len(tr):
            continue
        ytr = tr["label"].to_numpy()
        if clip is not None:
            ytr = np.clip(ytr, -clip, clip)
        model = fit_regressor(tr.select(cols).to_numpy(), ytr, params, objective)
        raw_ca = model.predict(ca.select(cols).to_numpy()) if len(ca) else np.array([])
        a, b = linear_calibration(raw_ca, ca["label"].to_numpy())
        raw = model.predict(te.select(cols).to_numpy()).astype(np.float64)
        y = te["label"].to_numpy()
        preds.append(
            pl.DataFrame(
                {
                    "ts": te["ts"],
                    "day": te["day"],
                    "mid": te["label_mid"],
                    "pred_raw": raw,
                    "pred_cal": a + b * raw,
                    "label": y,
                    "fold_id": [fold.fold_id] * len(te),
                }
            )
        )
        rows.append(
            {
                "fold_id": fold.fold_id,
                "test": ",".join(d.isoformat() for d in fold.test),
                "n_train": len(tr),
                "n_test": len(te),
                "calib_a": a,
                "calib_b": b,
                **{f"test_{k}": v for k, v in fit_stats(raw, y).items()},
            }
        )
    return (pl.concat(preds) if preds else pl.DataFrame()), pl.DataFrame(rows)


def fit_stats(pred: np.ndarray, y: np.ndarray) -> dict:
    """Out-of-sample fit of predicted vs actual move.

    r2_vs_zero = 1 - SSE / sum(y^2): skill over predicting no move (the honest baseline for a trader).
    r2 = 1 - SSE / sum((y - mean y)^2): the usual R^2 with the test-set mean (not knowable in advance).
    sign_hit = share of minutes with a nonzero move where the predicted sign matches the actual sign."""
    pred, y = np.asarray(pred, float), np.asarray(y, float)
    n = len(y)
    if n < 3:
        return {
            "n": n,
            "corr": np.nan,
            "spearman": np.nan,
            "r2": np.nan,
            "r2_vs_zero": np.nan,
            "sign_hit": np.nan,
        }
    sse = float(np.sum((y - pred) ** 2))
    sst = float(np.sum((y - y.mean()) ** 2))
    s0 = float(np.sum(y**2))
    nz = y != 0
    corr = float(np.corrcoef(pred, y)[0, 1]) if np.std(pred) > 0 and np.std(y) > 0 else np.nan
    rp = pl.Series(pred).rank().to_numpy()
    ry = pl.Series(y).rank().to_numpy()
    spear = float(np.corrcoef(rp, ry)[0, 1]) if np.std(rp) > 0 and np.std(ry) > 0 else np.nan
    return {
        "n": n,
        "corr": corr,
        "spearman": spear,
        "r2": 1 - sse / sst if sst > 0 else np.nan,
        "r2_vs_zero": 1 - sse / s0 if s0 > 0 else np.nan,
        "sign_hit": float(np.mean(np.sign(pred[nz]) == np.sign(y[nz]))) if nz.any() else np.nan,
    }

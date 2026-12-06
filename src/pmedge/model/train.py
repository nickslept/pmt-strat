"""XGBoost classifier for one outcome: "buying <outcome> now hits target"."""

from __future__ import annotations

import numpy as np
import polars as pl
import xgboost as xgb

NON_FEATURES = {
    "ts",
    "is_valid",
    "outcome",
    "label",
    "entry_px",
    "entry_sz",
    "target_px",
    "stop_px",
    "exit_ts",
    "exit_reason",
    "book_age_s_label",
}


def feature_columns(df: pl.DataFrame) -> list[str]:
    return [c for c in df.columns if c not in NON_FEATURES and df.schema[c].is_numeric()]


class ConstantModel:
    """Fallback when the training slice has a single class."""

    def __init__(self, p: float):
        self.p = float(p)

    def predict_proba(self, x: np.ndarray) -> np.ndarray:
        p = np.full(len(x), self.p)
        return np.column_stack([1 - p, p])


def fit_xgb(x: np.ndarray, y: np.ndarray, params: dict, seed: int = 0):
    if len(np.unique(y)) < 2:
        return ConstantModel(y.mean() if len(y) else 0.0)
    model = xgb.XGBClassifier(
        objective="binary:logistic",
        eval_metric="logloss",
        tree_method="hist",
        random_state=seed,
        n_jobs=4,
        **params,
    )
    model.fit(x, y)
    return model


def predict(model, x: np.ndarray) -> np.ndarray:
    return model.predict_proba(x)[:, 1]

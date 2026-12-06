"""Isotonic calibration fit on a held-out slice."""

from __future__ import annotations

import numpy as np
from sklearn.isotonic import IsotonicRegression


class Calibrator:
    def __init__(self):
        self.iso: IsotonicRegression | None = None
        self.const: float | None = None

    def fit(self, p_raw: np.ndarray, y: np.ndarray) -> Calibrator:
        if len(y) == 0:
            self.const = 0.0
        elif len(np.unique(y)) < 2:
            # One class only in the calibration slice: the honest estimate is its base rate.
            self.const = float(y.mean())
        else:
            self.iso = IsotonicRegression(y_min=0.0, y_max=1.0, out_of_bounds="clip").fit(p_raw, y)
        return self

    def transform(self, p_raw: np.ndarray) -> np.ndarray:
        if self.iso is None:
            return np.full(len(p_raw), self.const if self.const is not None else 0.0)
        return self.iso.predict(p_raw)


def brier(p: np.ndarray, y: np.ndarray) -> float:
    return float(np.mean((p - y) ** 2)) if len(y) else float("nan")


def auc(p: np.ndarray, y: np.ndarray) -> float:
    if len(np.unique(y)) < 2:
        return float("nan")
    from sklearn.metrics import roc_auc_score

    return float(roc_auc_score(y, p))


def reliability(p: np.ndarray, y: np.ndarray, bins: int = 10) -> list[tuple[float, float, int]]:
    """(mean predicted, observed rate, count) per probability bin."""
    edges = np.linspace(0, 1, bins + 1)
    out = []
    idx = np.clip(np.digitize(p, edges) - 1, 0, bins - 1)
    for b in range(bins):
        m = idx == b
        if m.any():
            out.append((float(p[m].mean()), float(y[m].mean()), int(m.sum())))
    return out

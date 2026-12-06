"""Walk-forward training: train on N days, calibrate on the next calib_days, test on the next test_days.

Every test day is outside its own training and calibration slices (whole trading days; labels never run
past exit_time, so days do not overlap).
"""

from __future__ import annotations

import json
import pickle
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import numpy as np
import polars as pl

from pmedge.model.calibrate import Calibrator, auc, brier, reliability
from pmedge.model.train import feature_columns, fit_xgb, predict
from pmedge.store.io import available_days, read_days

OUTCOMES = ("yes", "no")


@dataclass(frozen=True)
class Fold:
    fold_id: str
    train: tuple[date, ...]
    calib: tuple[date, ...]
    test: tuple[date, ...]


def make_folds(days: list[date], window: int, mode: str, calib_days: int, test_days: int) -> list[Fold]:
    folds = []
    start = window + calib_days
    i = start
    while i + test_days <= len(days):
        cal = days[i - calib_days : i]
        tr = (
            days[max(0, i - calib_days - window) : i - calib_days]
            if mode == "rolling"
            else days[: i - calib_days]
        )
        te = days[i : i + test_days]
        folds.append(Fold(f"w{window}_{te[0].isoformat()}", tuple(tr), tuple(cal), tuple(te)))
        i += test_days
    return folds


def load_dataset(root: Path, days: list[date]) -> pl.DataFrame:
    """Join features (valid rows) with labels on ts, one row per (ts, outcome)."""
    feats = read_days(root, "features", days)
    labs = read_days(root, "labels", days)
    if not len(feats) or not len(labs):
        return pl.DataFrame()
    feats = feats.filter(pl.col("is_valid"))
    labs = labs.select("ts", "outcome", "label", pl.col("book_age_s").alias("book_age_s_label"))
    return labs.join(feats, on="ts", how="inner").sort(["ts", "outcome"])


def _xy(df: pl.DataFrame, cols: list[str]) -> tuple[np.ndarray, np.ndarray]:
    x = df.select(cols).to_numpy().astype(np.float64)
    y = df["label"].to_numpy().astype(np.int8)
    return x, y


def _day_of(df: pl.DataFrame) -> pl.Series:
    from pmedge.timeutil import ET

    return (
        pl.from_epoch(df["ts"], time_unit="ns")
        .dt.replace_time_zone("UTC")
        .dt.convert_time_zone(str(ET))
        .dt.date()
    )


def run_walkforward(
    cfg, root: Path, window: int, out_dir: Path | None = None, days: list[date] | None = None
):
    """Returns (predictions, fold_table). Saves models and tables under out_dir when given."""
    m = cfg.model
    if days is None:
        days = sorted(set(available_days(root, "features")) & set(available_days(root, "labels")))
    data = load_dataset(root, days)
    if not len(data):
        raise RuntimeError("no features/labels found")
    data = data.with_columns(_day_of(data).alias("day"))
    cols = feature_columns(data.drop("day"))
    folds = make_folds(days, window, m.window_mode, m.calib_days, m.test_days)
    preds, rows = [], []
    params = m.xgb.model_dump()
    for fold in folds:
        for outcome in OUTCOMES:
            d = data.filter(pl.col("outcome") == outcome)
            tr = d.filter(pl.col("day").is_in(list(fold.train)))
            ca = d.filter(pl.col("day").is_in(list(fold.calib)))
            te = d.filter(pl.col("day").is_in(list(fold.test)))
            assert not set(fold.test) & (set(fold.train) | set(fold.calib))
            if not len(te):
                continue
            xtr, ytr = _xy(tr, cols)
            model = fit_xgb(xtr, ytr, params)
            xca, yca = _xy(ca, cols)
            cal = Calibrator().fit(predict(model, xca) if len(xca) else np.array([]), yca)
            xte, yte = _xy(te, cols)
            p_raw = predict(model, xte).astype(np.float64)
            p_cal = cal.transform(p_raw).astype(np.float64)
            model_id = f"{fold.fold_id}_{outcome}"
            preds.append(
                pl.DataFrame(
                    {
                        "ts": te["ts"],
                        "outcome": [outcome] * len(te),
                        "p_raw": p_raw,
                        "p_cal": p_cal,
                        "model_id": [model_id] * len(te),
                        "fold_id": [fold.fold_id] * len(te),
                        "label": yte,
                    }
                )
            )
            rows.append(
                {
                    "fold_id": fold.fold_id,
                    "outcome": outcome,
                    "window": window,
                    "train_start": fold.train[0].isoformat() if fold.train else None,
                    "train_end": fold.train[-1].isoformat() if fold.train else None,
                    "calib": ",".join(x.isoformat() for x in fold.calib),
                    "test": ",".join(x.isoformat() for x in fold.test),
                    "n_train": len(tr),
                    "pos_train": int(ytr.sum()),
                    "n_calib": len(ca),
                    "pos_calib": int(yca.sum()),
                    "n_test": len(te),
                    "pos_test": int(yte.sum()),
                    "brier_raw": brier(p_raw, yte),
                    "brier_cal": brier(p_cal, yte),
                    "brier_base": brier(np.full(len(yte), ytr.mean() if len(ytr) else 0.0), yte),
                    "auc": auc(p_raw, yte),
                    "max_p_cal": float(p_cal.max()) if len(p_cal) else float("nan"),
                }
            )
            if out_dir is not None:
                (out_dir / "models").mkdir(parents=True, exist_ok=True)
                with open(out_dir / "models" / f"{model_id}.pkl", "wb") as f:
                    pickle.dump({"model": model, "calibrator": cal, "features": cols}, f)
    predictions = pl.concat(preds) if preds else pl.DataFrame()
    fold_table = pl.DataFrame(rows)
    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        predictions.write_parquet(out_dir / "predictions.parquet")
        fold_table.write_csv(out_dir / "folds.csv")
        if len(predictions):
            rel = {
                o: reliability(
                    predictions.filter(pl.col("outcome") == o)["p_cal"].to_numpy(),
                    predictions.filter(pl.col("outcome") == o)["label"].to_numpy(),
                )
                for o in OUTCOMES
            }
            (out_dir / "reliability.json").write_text(json.dumps(rel, indent=2))
            save_calibration_plot(predictions, out_dir / "calibration.png")
        (out_dir / "features.json").write_text(json.dumps(cols, indent=2))
    return predictions, fold_table


def save_calibration_plot(predictions: pl.DataFrame, path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(5, 5))
    ax.plot([0, 1], [0, 1], color="#999", lw=1, ls="--")
    for o, color in (("yes", "#2a6fdb"), ("no", "#d9822b")):
        sub = predictions.filter(pl.col("outcome") == o)
        if not len(sub):
            continue
        pts = reliability(sub["p_cal"].to_numpy(), sub["label"].to_numpy())
        ax.plot([p for p, _, _ in pts], [r for _, r, _ in pts], marker="o", color=color, label=f"buy {o}")
    ax.set_xlabel("Calibrated probability")
    ax.set_ylabel("Observed hit rate")
    ax.set_title("Calibration on test days")
    ax.legend()
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)

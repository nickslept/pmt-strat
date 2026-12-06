from __future__ import annotations

from datetime import date

import numpy as np
import polars as pl

from pmedge.model.calibrate import Calibrator, brier
from pmedge.model.walkforward import make_folds, run_walkforward
from pmedge.store.io import write_day
from pmedge.timeutil import et_ns, trading_days


def test_folds_never_overlap():
    days = trading_days("2026-09-22", "2026-12-04")
    for w, mode in ((10, "rolling"), (20, "expanding")):
        folds = make_folds(days, w, mode, 2, 1)
        assert folds
        for f in folds:
            assert not set(f.test) & (set(f.train) | set(f.calib))
            assert max(f.train) < min(f.calib) < min(f.test)
            if mode == "rolling":
                assert len(f.train) == w
        assert len(folds) == len(days) - w - 2


def test_calibrator_single_class():
    c = Calibrator().fit(np.array([0.2, 0.7]), np.array([0, 0]))
    assert (c.transform(np.array([0.9])) == 0).all()
    c = Calibrator().fit(np.array([0.1, 0.2, 0.8, 0.9]), np.array([0, 0, 1, 1]))
    assert c.transform(np.array([0.95]))[0] == 1.0


def test_walkforward_learns_signal(tmp_path, cfg):
    rng = np.random.default_rng(0)
    days = trading_days("2026-10-01", "2026-10-30")
    for d in days:
        ts = [et_ns(d, "09:30") + i * 60_000_000_000 for i in range(120)]
        x = rng.normal(size=120)
        write_day(
            tmp_path,
            "features",
            d,
            pl.DataFrame({"ts": ts, "f1": x, "f2": rng.normal(size=120), "is_valid": [True] * 120}),
        )
        lab = []
        for o, sign in (("yes", 1), ("no", -1)):
            y = (sign * x + rng.normal(scale=0.5, size=120) > 0.5).astype(np.int8)
            lab.append(
                pl.DataFrame(
                    {
                        "ts": ts,
                        "outcome": [o] * 120,
                        "entry_px": 0.5,
                        "entry_sz": 100.0,
                        "target_px": 0.55,
                        "stop_px": 0.44,
                        "label": y,
                        "exit_ts": ts,
                        "exit_reason": ["x"] * 120,
                        "book_age_s": 1.0,
                    }
                )
            )
        write_day(tmp_path, "labels", d, pl.concat(lab))
    c = cfg.with_overrides(**{"model.xgb.n_estimators": 30})
    preds, folds = run_walkforward(c, tmp_path, window=10, out_dir=tmp_path / "run")
    assert len(folds) == 2 * (len(days) - 12)
    assert (folds["brier_cal"] < folds["brier_base"]).mean() > 0.8
    assert (folds["auc"] > 0.75).all()
    assert (tmp_path / "run" / "calibration.png").exists()
    test_days = {date.fromisoformat(t) for t in folds["test"]}
    assert min(test_days) == days[12]
    assert brier(preds["p_cal"].to_numpy(), preds["label"].to_numpy()) < 0.2

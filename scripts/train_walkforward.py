"""Walk-forward training for each window size in the sweep.

uv run python scripts/train_walkforward.py [--windows 10 20 30] [--run-id NAME]
Writes data/runs/<run_id>/w<N>/{predictions.parquet, folds.csv, calibration.png, models/}.
"""

from __future__ import annotations

import argparse
from datetime import datetime

import polars as pl

from pmedge.config import load_settings
from pmedge.model.walkforward import run_walkforward


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config")
    ap.add_argument("--windows", type=int, nargs="*")
    ap.add_argument("--run-id", default=datetime.now().strftime("wf_%Y%m%d_%H%M"))
    a = ap.parse_args()
    cfg = load_settings(a.config)
    root = cfg.data.root_path
    run_dir = root / "runs" / a.run_id
    for w in a.windows or cfg.model.window_sweep:
        out = run_dir / f"w{w}"
        preds, folds = run_walkforward(cfg, root, w, out_dir=out)
        cfg.with_overrides(**{"model.train_window_days": w}).dump_json(out / "config.json")
        if len(folds):
            s = folds.group_by("outcome").agg(
                n_folds=pl.len(),
                brier_cal=pl.col("brier_cal").mean(),
                brier_base=pl.col("brier_base").mean(),
                auc=pl.col("auc").mean(),
            )
            print(f"window {w}: {len(folds) // 2} test days\n{s}")
        else:
            print(f"window {w}: no folds (not enough days)")
    print(f"run dir: {run_dir}")


if __name__ == "__main__":
    main()

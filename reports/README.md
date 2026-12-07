# Reports

December market ("AI bubble burst in 2026?", pmdata books only, Mar 16 to Nov 13, 2026; Nick, Dec 6-7):
- `2026-12-07_december/`: every model (taker, maker, combined, threshold sweep, move model) plus perfect foresight; summary in its README.

June market:

Current (pmdata books only, Sep 22 to Nov 13, 2026; Nick, Dec 6):
- `2026-12-06_pmdata_only_run/`: taker strategy, walk-forward 10/20/30-day windows, 1c target.
- `2026-12-06_oracle_sweep_pmdata_only.md`: taker rules with perfect foresight, targets 1-3c x stops 3-10c.
- `2026-12-06_maker_run/`: maker (resting order) strategy, queue-based fills, both cancel rules.
- `2026-12-06_combined_run/`: taker vs maker vs combined at targets 0.25c, 0.5c and 1c, with peak capital.
- `2026-12-06_move_run/`: midpoint-move regression (15/30/60-minute horizons), fit statistics, backtests and perfect-foresight bound (`scripts/run_move.py`).
- `2026-12-06_threshold_sweep/`: taker entry thresholds 0.05 to 0.60 with fixed size (Kelly off), and a ranking check.

Superseded (included Predexon snapshot days, which have since been removed):
`2026-12-06_first_run/`, `2026-12-06_pmdata_run/`, `2026-12-06_target1c_run/`, `2026-12-06_oracle_sweep.md`.

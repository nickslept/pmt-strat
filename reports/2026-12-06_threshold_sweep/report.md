# Taker threshold sweep (fixed size, Kelly off)

pmdata days 2026-09-22 to 2026-11-13; walk-forward 10-day window, 27 test days (2026-10-08 to 2026-11-13). Stop 6¢. Each minute the calibrated probability is at least the threshold, buy the fixed size at the ask (capped by the shown ask and 400 shares per side); exits as in the main backtest. Win rate = share of lots with positive P&L; break-even = the win rate these lots needed, L / (W + L) with W the target and L the stop distance plus both taker fees. Defaults are unchanged.

## Target 1c, 10 shares per entry

| Threshold | Lots | Days traded | Win rate | Break-even win rate | Net P&L | P&L per share | Stops | Peak capital | Fees |
|---|---|---|---|---|---|---|---|---|---|
| 0.05 | 160 | 2 | 50.0% | 88.3% | $-20.31 | -1.27¢ | 0 | $404.00 | $12.31 |
| 0.1 | 160 | 2 | 50.0% | 88.3% | $-20.31 | -1.27¢ | 0 | $404.00 | $12.31 |
| 0.15 | 160 | 2 | 50.0% | 88.3% | $-20.31 | -1.27¢ | 0 | $404.00 | $12.31 |
| 0.2 | 160 | 2 | 50.0% | 88.3% | $-20.31 | -1.27¢ | 0 | $404.00 | $12.31 |
| 0.3 | 0 | 0 | n/a | n/a | $0.00 | n/a | 0 | $0.00 | $0.00 |
| 0.4 | 0 | 0 | n/a | n/a | $0.00 | n/a | 0 | $0.00 | $0.00 |
| 0.5 | 0 | 0 | n/a | n/a | $0.00 | n/a | 0 | $0.00 | $0.00 |
| 0.6 | 0 | 0 | n/a | n/a | $0.00 | n/a | 0 | $0.00 | $0.00 |

## Target 1c, 50 shares per entry

| Threshold | Lots | Days traded | Win rate | Break-even win rate | Net P&L | P&L per share | Stops | Peak capital | Fees |
|---|---|---|---|---|---|---|---|---|---|
| 0.05 | 32 | 2 | 50.0% | 88.3% | $-20.31 | -1.27¢ | 0 | $404.00 | $12.31 |
| 0.1 | 32 | 2 | 50.0% | 88.3% | $-20.31 | -1.27¢ | 0 | $404.00 | $12.31 |
| 0.15 | 32 | 2 | 50.0% | 88.3% | $-20.31 | -1.27¢ | 0 | $404.00 | $12.31 |
| 0.2 | 32 | 2 | 50.0% | 88.3% | $-20.31 | -1.27¢ | 0 | $404.00 | $12.31 |
| 0.3 | 0 | 0 | n/a | n/a | $0.00 | n/a | 0 | $0.00 | $0.00 |
| 0.4 | 0 | 0 | n/a | n/a | $0.00 | n/a | 0 | $0.00 | $0.00 |
| 0.5 | 0 | 0 | n/a | n/a | $0.00 | n/a | 0 | $0.00 | $0.00 |
| 0.6 | 0 | 0 | n/a | n/a | $0.00 | n/a | 0 | $0.00 | $0.00 |

## Target 2c, 10 shares per entry

| Threshold | Lots | Days traded | Win rate | Break-even win rate | Net P&L | P&L per share | Stops | Peak capital | Fees |
|---|---|---|---|---|---|---|---|---|---|
| 0.05 | 160 | 2 | 50.0% | 79.0% | $-20.31 | -1.27¢ | 0 | $404.00 | $12.31 |
| 0.1 | 160 | 2 | 50.0% | 79.0% | $-20.31 | -1.27¢ | 0 | $404.00 | $12.31 |
| 0.15 | 160 | 2 | 50.0% | 79.0% | $-20.31 | -1.27¢ | 0 | $404.00 | $12.31 |
| 0.2 | 160 | 2 | 50.0% | 79.0% | $-20.31 | -1.27¢ | 0 | $404.00 | $12.31 |
| 0.3 | 0 | 0 | n/a | n/a | $0.00 | n/a | 0 | $0.00 | $0.00 |
| 0.4 | 0 | 0 | n/a | n/a | $0.00 | n/a | 0 | $0.00 | $0.00 |
| 0.5 | 0 | 0 | n/a | n/a | $0.00 | n/a | 0 | $0.00 | $0.00 |
| 0.6 | 0 | 0 | n/a | n/a | $0.00 | n/a | 0 | $0.00 | $0.00 |

## Target 2c, 50 shares per entry

| Threshold | Lots | Days traded | Win rate | Break-even win rate | Net P&L | P&L per share | Stops | Peak capital | Fees |
|---|---|---|---|---|---|---|---|---|---|
| 0.05 | 32 | 2 | 50.0% | 79.0% | $-20.31 | -1.27¢ | 0 | $404.00 | $12.31 |
| 0.1 | 32 | 2 | 50.0% | 79.0% | $-20.31 | -1.27¢ | 0 | $404.00 | $12.31 |
| 0.15 | 32 | 2 | 50.0% | 79.0% | $-20.31 | -1.27¢ | 0 | $404.00 | $12.31 |
| 0.2 | 32 | 2 | 50.0% | 79.0% | $-20.31 | -1.27¢ | 0 | $404.00 | $12.31 |
| 0.3 | 0 | 0 | n/a | n/a | $0.00 | n/a | 0 | $0.00 | $0.00 |
| 0.4 | 0 | 0 | n/a | n/a | $0.00 | n/a | 0 | $0.00 | $0.00 |
| 0.5 | 0 | 0 | n/a | n/a | $0.00 | n/a | 0 | $0.00 | $0.00 |
| 0.6 | 0 | 0 | n/a | n/a | $0.00 | n/a | 0 | $0.00 | $0.00 |

## Target 3c, 10 shares per entry

| Threshold | Lots | Days traded | Win rate | Break-even win rate | Net P&L | P&L per share | Stops | Peak capital | Fees |
|---|---|---|---|---|---|---|---|---|---|
| 0.05 | 160 | 2 | 50.0% | 71.5% | $-20.31 | -1.27¢ | 0 | $404.00 | $12.31 |
| 0.1 | 160 | 2 | 50.0% | 71.5% | $-20.31 | -1.27¢ | 0 | $404.00 | $12.31 |
| 0.15 | 160 | 2 | 50.0% | 71.5% | $-20.31 | -1.27¢ | 0 | $404.00 | $12.31 |
| 0.2 | 0 | 0 | n/a | n/a | $0.00 | n/a | 0 | $0.00 | $0.00 |
| 0.3 | 0 | 0 | n/a | n/a | $0.00 | n/a | 0 | $0.00 | $0.00 |
| 0.4 | 0 | 0 | n/a | n/a | $0.00 | n/a | 0 | $0.00 | $0.00 |
| 0.5 | 0 | 0 | n/a | n/a | $0.00 | n/a | 0 | $0.00 | $0.00 |
| 0.6 | 0 | 0 | n/a | n/a | $0.00 | n/a | 0 | $0.00 | $0.00 |

## Target 3c, 50 shares per entry

| Threshold | Lots | Days traded | Win rate | Break-even win rate | Net P&L | P&L per share | Stops | Peak capital | Fees |
|---|---|---|---|---|---|---|---|---|---|
| 0.05 | 32 | 2 | 50.0% | 71.5% | $-20.31 | -1.27¢ | 0 | $404.00 | $12.31 |
| 0.1 | 32 | 2 | 50.0% | 71.5% | $-20.31 | -1.27¢ | 0 | $404.00 | $12.31 |
| 0.15 | 32 | 2 | 50.0% | 71.5% | $-20.31 | -1.27¢ | 0 | $404.00 | $12.31 |
| 0.2 | 0 | 0 | n/a | n/a | $0.00 | n/a | 0 | $0.00 | $0.00 |
| 0.3 | 0 | 0 | n/a | n/a | $0.00 | n/a | 0 | $0.00 | $0.00 |
| 0.4 | 0 | 0 | n/a | n/a | $0.00 | n/a | 0 | $0.00 | $0.00 |
| 0.5 | 0 | 0 | n/a | n/a | $0.00 | n/a | 0 | $0.00 | $0.00 |
| 0.6 | 0 | 0 | n/a | n/a | $0.00 | n/a | 0 | $0.00 | $0.00 |

## Does the model rank minutes at all?

Win rate (label = 1) among the test minutes with the highest raw model score, against the base rate for all test minutes. A model with ranking skill shows top rates well above the base rate.

| target | outcome | minutes | base_rate | top 0.1% | top 0.5% | top 1% | top 5% | top 10% | days with a win |
|---|---|---|---|---|---|---|---|---|---|
| 1c | yes | 9747 | 1.5% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 1 |
| 1c | no | 9747 | 1.9% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 1 |
| 2c | yes | 9747 | 1.5% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 1 |
| 2c | no | 9747 | 1.9% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 1 |
| 3c | yes | 9747 | 1.5% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 1 |
| 3c | no | 9747 | 1.3% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 1 |

| target | outcome | AUC | Brier | Brier (base rate) |
|---|---|---|---|---|
| 1c | yes | 0.462396 | 0.0182 | 0.0149 |
| 1c | no | 0.462231 | 0.0245 | 0.0190 |
| 2c | yes | 0.462396 | 0.0182 | 0.0149 |
| 2c | no | 0.462235 | 0.0243 | 0.0189 |
| 3c | yes | 0.462408 | 0.0177 | 0.0146 |
| 3c | no | 0.462458 | 0.0159 | 0.0133 |

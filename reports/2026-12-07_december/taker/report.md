# pmedge backtest report: AI bubble burst in 2026?

Generated 2026-12-07 00:45 local. Data 2026-03-16 to 2026-11-13 (170 trading days). Polymarket books: pmdata.dev (every book change; pmdata days only). Stocks: Alpaca IEX midpoint each minute. Decision grid: 1 minute. All results are walk-forward test days only, after fees, vs a do-nothing baseline of $0.

## Settings

Bankroll $1,000; profit target 1¢/share after fees; stop 6¢ below entry; entry threshold 0.6; Kelly fraction 0.25; max 400 shares per side; latency 500 ms; taker fee rate 0.04; entries 09:30 to 15:30 ET, closing exit 15:50 ET (merge vs sell). Calibration 2 days, test 1 day, rolling windows 10, 20, 30. Full config: `config.json`.

## Headline (fill fraction 1.0)

| Metric | 10-day window | 20-day window | 30-day window |
|---|---|---|---|
| Net P&L | $-9.13 | $-73.35 | $-319.68 |
| P&L per share | -0.76¢ | -3.66¢ | -6.00¢ |
| Lots | 16 | 18 | 111 |
| Days traded / test days | 3 / 158 | 5 / 148 | 7 / 138 |
| Max drawdown | $9.13 | $73.35 | $319.68 |
| Max drawdown % | 0.9% | 7.3% | 32.0% |
| Sharpe (annualised) | -1.98 | -2.06 | -1.98 |
| Sortino (annualised) | -1.97 | -2.05 | -1.97 |
| Calmar | -1.00 | -1.00 | -1.00 |
| Hit rate (take-profit) | 0.0% | 0.0% | 0.0% |
| Win rate (P&L > 0) | 0.0% | 0.0% | 0.0% |
| Average win | n/a | n/a | n/a |
| Average loss | $-0.57 | $-4.07 | $-2.88 |
| Profit factor | 0.00 | 0.00 | 0.00 |
| Expectancy per lot | $-0.57 | $-4.07 | $-2.88 |
| Shares traded per day | 7.59 | 13.55 | 38.59 |
| Exposure (avg, share of bankroll) | 0.3% | 0.1% | 0.5% |
| Fees paid | $6.45 | $15.47 | $56.22 |
| Exit mix: take_profit | 0.0% | 0.0% | 0.0% |
| Exit mix: stop | 0.0% | 22.2% | 70.3% |
| Exit mix: eod_merge | 0.0% | 0.0% | 0.0% |
| Exit mix: eod_sell | 100.0% | 77.8% | 29.7% |

![equity](equity.png)

## Fill fraction sensitivity

| Metric | w10 fill 1.0 | w10 fill 0.5 | w10 fill 0.25 | w20 fill 1.0 | w20 fill 0.5 | w20 fill 0.25 | w30 fill 1.0 | w30 fill 0.5 | w30 fill 0.25 |
|---|---|---|---|---|---|---|---|---|---|
| Net P&L | $-9.13 | $-9.07 | $-9.69 | $-73.35 | $-72.91 | $-64.52 | $-319.68 | $-209.84 | $-158.88 |
| P&L per share | -0.76¢ | -0.76¢ | -0.81¢ | -3.66¢ | -3.65¢ | -3.66¢ | -6.00¢ | -4.80¢ | -4.21¢ |
| Lots | 16 | 24 | 31 | 18 | 24 | 35 | 111 | 127 | 121 |
| Days traded / test days | 3 / 158 | 3 / 158 | 3 / 158 | 5 / 148 | 4 / 148 | 4 / 148 | 7 / 138 | 7 / 138 | 7 / 138 |
| Max drawdown | $9.13 | $9.07 | $9.69 | $73.35 | $72.91 | $64.52 | $319.68 | $209.84 | $158.88 |
| Max drawdown % | 0.9% | 0.9% | 1.0% | 7.3% | 7.3% | 6.5% | 32.0% | 21.0% | 15.9% |
| Sharpe (annualised) | -1.98 | -1.98 | -2.04 | -2.06 | -2.05 | -2.08 | -1.98 | -2.11 | -2.24 |
| Sortino (annualised) | -1.97 | -1.97 | -2.03 | -2.05 | -2.04 | -2.07 | -1.97 | -2.10 | -2.23 |
| Calmar | -1.00 | -1.00 | -1.00 | -1.00 | -1.00 | -1.00 | -1.00 | -1.00 | -1.00 |
| Hit rate (take-profit) | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% |
| Win rate (P&L > 0) | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% |
| Average win | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| Average loss | $-0.57 | $-0.38 | $-0.31 | $-4.07 | $-3.04 | $-1.84 | $-2.88 | $-1.65 | $-1.31 |
| Profit factor | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| Expectancy per lot | $-0.57 | $-0.38 | $-0.31 | $-4.07 | $-3.04 | $-1.84 | $-2.88 | $-1.65 | $-1.31 |
| Shares traded per day | 7.59 | 7.59 | 7.59 | 13.55 | 13.51 | 11.91 | 38.59 | 31.71 | 27.36 |
| Exposure (avg, share of bankroll) | 0.3% | 0.3% | 0.3% | 0.1% | 0.1% | 0.1% | 0.5% | 0.5% | 0.5% |
| Fees paid | $6.45 | $6.45 | $6.43 | $15.47 | $15.39 | $13.51 | $56.22 | $43.23 | $36.17 |
| Exit mix: take_profit | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% |
| Exit mix: stop | 0.0% | 0.0% | 0.0% | 22.2% | 16.7% | 14.3% | 70.3% | 55.9% | 33.9% |
| Exit mix: eod_merge | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% |
| Exit mix: eod_sell | 100.0% | 100.0% | 100.0% | 77.8% | 83.3% | 85.7% | 29.7% | 44.1% | 66.1% |

## Book age: all decisions vs only books at most 15 minutes old

Age = time since the book last changed at the time of the decision.

| Metric | w10 all books | w10 books <= 15 min | w10 oracle (perfect labels) | w20 all books | w20 books <= 15 min | w20 oracle (perfect labels) | w30 all books | w30 books <= 15 min | w30 oracle (perfect labels) |
|---|---|---|---|---|---|---|---|---|---|
| Net P&L | $-9.13 | $-9.13 | $67.38 | $-73.35 | $-73.35 | $58.38 | $-319.68 | $-319.68 | $50.24 |
| P&L per share | -0.76¢ | -0.76¢ | 1.24¢ | -3.66¢ | -3.66¢ | 1.31¢ | -6.00¢ | -6.00¢ | 1.24¢ |
| Lots | 16 | 16 | 124 | 18 | 18 | 100 | 111 | 111 | 81 |
| Days traded / test days | 3 / 158 | 3 / 158 | 9 / 158 | 5 / 148 | 5 / 148 | 8 / 148 | 7 / 138 | 7 / 138 | 7 / 138 |
| Max drawdown | $9.13 | $9.13 | $2.36 | $73.35 | $73.35 | $2.36 | $319.68 | $319.68 | $2.36 |
| Max drawdown % | 0.9% | 0.9% | 0.2% | 7.3% | 7.3% | 0.2% | 32.0% | 32.0% | 0.2% |
| Sharpe (annualised) | -1.98 | -1.98 | 3.12 | -2.06 | -2.06 | 2.94 | -1.98 | -1.98 | 2.75 |
| Sortino (annualised) | -1.97 | -1.97 | 36.33 | -2.05 | -2.05 | 32.39 | -1.97 | -1.97 | 28.76 |
| Calmar | -1.00 | -1.00 | 29.56 | -1.00 | -1.00 | 25.39 | -1.00 | -1.00 | 21.68 |
| Hit rate (take-profit) | 0.0% | 0.0% | 100.0% | 0.0% | 0.0% | 100.0% | 0.0% | 0.0% | 100.0% |
| Win rate (P&L > 0) | 0.0% | 0.0% | 93.5% | 0.0% | 0.0% | 96.0% | 0.0% | 0.0% | 96.3% |
| Average win | n/a | n/a | $0.69 | n/a | n/a | $0.71 | n/a | n/a | $0.69 |
| Average loss | $-0.57 | $-0.57 | $-1.57 | $-4.07 | $-4.07 | $-2.51 | $-2.88 | $-2.88 | $-1.11 |
| Profit factor | 0.00 | 0.00 | 6.36 | 0.00 | 0.00 | 6.81 | 0.00 | 0.00 | 16.11 |
| Expectancy per lot | $-0.57 | $-0.57 | $0.54 | $-4.07 | $-4.07 | $0.58 | $-2.88 | $-2.88 | $0.62 |
| Shares traded per day | 7.59 | 7.59 | 34.35 | 13.55 | 13.55 | 30.19 | 38.59 | 38.59 | 29.41 |
| Exposure (avg, share of bankroll) | 0.3% | 0.3% | 0.4% | 0.1% | 0.1% | 0.3% | 0.5% | 0.5% | 0.3% |
| Fees paid | $6.45 | $6.45 | $57.46 | $15.47 | $15.47 | $45.73 | $56.22 | $56.22 | $41.49 |
| Exit mix: take_profit | 0.0% | 0.0% | 100.0% | 0.0% | 0.0% | 100.0% | 0.0% | 0.0% | 100.0% |
| Exit mix: stop | 0.0% | 0.0% | 0.0% | 22.2% | 22.2% | 0.0% | 70.3% | 70.3% | 0.0% |
| Exit mix: eod_merge | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% |
| Exit mix: eod_sell | 100.0% | 100.0% | 0.0% | 77.8% | 77.8% | 0.0% | 29.7% | 29.7% | 0.0% |

The oracle sets p_cal to the true label (1 or 0) and runs the same trading rules. Labels describe buying at the untouched best ask, while the backtest's own buys deplete that ask until the book next updates, so later oracle lots fill at worse prices than their label assumed and can still stop out. Take-profit sales also walk the bid book, so large lots can exit below the target. It is an upper bound on what these rules can earn from a perfect signal, not a guaranteed profit.

## Labels (all days)

| outcome | n | base_rate | take_profit | stop | cutoff | median_book_age_s |
|---|---|---|---|---|---|---|
| no | 61370 | 0.008 | 0.008 | 0.031 | 0.961 | 41.808 |
| yes | 61370 | 0.025 | 0.025 | 0.020 | 0.955 | 41.808 |

## Model, per window

### 10-day rolling window (158 test days, 2026-04-01 to 2026-11-13)

| Outcome | Test days | Brier (calibrated) | Brier (base rate) | AUC | Test base rate | Max p_cal |
|---|---|---|---|---|---|---|
| buy yes | 158 | 0.0371 | 0.0226 | n/a | 2.3% | 0.99 |
| buy no | 158 | 0.0079 | 0.0063 | n/a | 0.6% | 1.00 |

- buy yes: Brier 0.0371 (base rate 0.0229), pooled AUC 0.466; 566 minutes at p_cal >= 0.6, precision there 0.0%
- buy no: Brier 0.0079 (base rate 0.0060), pooled AUC 0.480; 51 minutes at p_cal >= 0.6, precision there 0.0%
- Decision outcomes (fill 1.0): below_threshold 113,459, min_order 402, no_edge 199, bought 16

![calibration](calibration_w10.png)

### 20-day rolling window (148 test days, 2026-04-16 to 2026-11-13)

| Outcome | Test days | Brier (calibrated) | Brier (base rate) | AUC | Test base rate | Max p_cal |
|---|---|---|---|---|---|---|
| buy yes | 148 | 0.0413 | 0.0215 | n/a | 2.2% | 1.00 |
| buy no | 148 | 0.0043 | 0.0039 | n/a | 0.4% | 0.79 |

- buy yes: Brier 0.0413 (base rate 0.0217), pooled AUC 0.463; 594 minutes at p_cal >= 0.6, precision there 0.0%
- buy no: Brier 0.0043 (base rate 0.0038), pooled AUC 0.483; 8 minutes at p_cal >= 0.6, precision there 0.0%
- Decision outcomes (fill 1.0): below_threshold 106,254, min_order 560, no_edge 24, bought 18

![calibration](calibration_w20.png)

### 30-day rolling window (138 test days, 2026-04-30 to 2026-11-13)

| Outcome | Test days | Brier (calibrated) | Brier (base rate) | AUC | Test base rate | Max p_cal |
|---|---|---|---|---|---|---|
| buy yes | 138 | 0.0461 | 0.0205 | n/a | 2.1% | 1.00 |
| buy no | 138 | 0.0069 | 0.0041 | n/a | 0.4% | 1.00 |

- buy yes: Brier 0.0461 (base rate 0.0207), pooled AUC 0.465; 1086 minutes at p_cal >= 0.6, precision there 0.0%
- buy no: Brier 0.0069 (base rate 0.0041), pooled AUC 0.490; 127 minutes at p_cal >= 0.6, precision there 0.0%
- Decision outcomes (fill 1.0): below_threshold 98,423, min_order 924, no_edge 178, bought 111

![calibration](calibration_w30.png)

# pmedge backtest report: Polymarket AI-bubble market (June 30, 2027)

Generated 2026-12-06 12:34 local. Data 2026-09-22 to 2026-12-04 (53 trading days). Polymarket books: Predexon trade-triggered snapshots. Stocks: Alpaca IEX midpoint each minute. Decision grid: 1 minute. All results are walk-forward test days only, after fees, vs a do-nothing baseline of $0.

## Settings

Bankroll $1,000; profit target 1¢/share after fees; stop 6¢ below entry; entry threshold 0.6; Kelly fraction 0.25; max 400 shares per side; latency 500 ms; taker fee rate 0.04; entries 09:30 to 15:30 ET, closing exit 15:50 ET (merge vs sell). Calibration 2 days, test 1 day, rolling windows 10, 20, 30. Full config: `config.json`.

## Headline (fill fraction 1.0)

| Metric | 10-day window | 20-day window | 30-day window |
|---|---|---|---|
| Net P&L | $0.00 | $0.00 | $0.00 |
| P&L per share | n/a | n/a | n/a |
| Lots | 0 | 0 | 0 |
| Days traded / test days | 0 / 41 | 0 / 31 | 0 / 21 |
| Max drawdown | $0.00 | $0.00 | $0.00 |
| Max drawdown % | 0.0% | 0.0% | 0.0% |
| Sharpe (annualised) | n/a | n/a | n/a |
| Sortino (annualised) | n/a | n/a | n/a |
| Calmar | n/a | n/a | n/a |
| Hit rate (take-profit) | n/a | n/a | n/a |
| Win rate (P&L > 0) | n/a | n/a | n/a |
| Average win | n/a | n/a | n/a |
| Average loss | n/a | n/a | n/a |
| Profit factor | n/a | n/a | n/a |
| Expectancy per lot | n/a | n/a | n/a |
| Shares traded per day | 0.00 | 0.00 | 0.00 |
| Exposure (avg, share of bankroll) | 0.0% | 0.0% | 0.0% |
| Fees paid | $0.00 | $0.00 | $0.00 |
| Exit mix: take_profit | 0.0% | 0.0% | 0.0% |
| Exit mix: stop | 0.0% | 0.0% | 0.0% |
| Exit mix: eod_merge | 0.0% | 0.0% | 0.0% |
| Exit mix: eod_sell | 0.0% | 0.0% | 0.0% |

![equity](equity.png)

## Fill fraction sensitivity

| Metric | w10 fill 1.0 | w10 fill 0.5 | w10 fill 0.25 | w20 fill 1.0 | w20 fill 0.5 | w20 fill 0.25 | w30 fill 1.0 | w30 fill 0.5 | w30 fill 0.25 |
|---|---|---|---|---|---|---|---|---|---|
| Net P&L | $0.00 | $0.00 | $0.00 | $0.00 | $0.00 | $0.00 | $0.00 | $0.00 | $0.00 |
| P&L per share | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| Lots | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| Days traded / test days | 0 / 41 | 0 / 41 | 0 / 41 | 0 / 31 | 0 / 31 | 0 / 31 | 0 / 21 | 0 / 21 | 0 / 21 |
| Max drawdown | $0.00 | $0.00 | $0.00 | $0.00 | $0.00 | $0.00 | $0.00 | $0.00 | $0.00 |
| Max drawdown % | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% |
| Sharpe (annualised) | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| Sortino (annualised) | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| Calmar | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| Hit rate (take-profit) | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| Win rate (P&L > 0) | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| Average win | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| Average loss | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| Profit factor | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| Expectancy per lot | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| Shares traded per day | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| Exposure (avg, share of bankroll) | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% |
| Fees paid | $0.00 | $0.00 | $0.00 | $0.00 | $0.00 | $0.00 | $0.00 | $0.00 | $0.00 |
| Exit mix: take_profit | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% |
| Exit mix: stop | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% |
| Exit mix: eod_merge | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% |
| Exit mix: eod_sell | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% |

## Book age: all decisions vs only books at most 15 minutes old

Books exist only when someone trades, so a decision can rest on a book that is hours old.

| Metric | w10 all books | w10 books <= 15 min | w10 oracle (perfect labels) | w20 all books | w20 books <= 15 min | w20 oracle (perfect labels) | w30 all books | w30 books <= 15 min | w30 oracle (perfect labels) |
|---|---|---|---|---|---|---|---|---|---|
| Net P&L | $0.00 | $0.00 | $-69.43 | $0.00 | $0.00 | $-69.43 | $0.00 | $0.00 | $-69.43 |
| P&L per share | n/a | n/a | -1.13¢ | n/a | n/a | -1.13¢ | n/a | n/a | -1.13¢ |
| Lots | 0 | 0 | 62 | 0 | 0 | 62 | 0 | 0 | 62 |
| Days traded / test days | 0 / 41 | 0 / 41 | 7 / 41 | 0 / 31 | 0 / 31 | 7 / 31 | 0 / 21 | 0 / 21 | 7 / 21 |
| Max drawdown | $0.00 | $0.00 | $83.23 | $0.00 | $0.00 | $83.23 | $0.00 | $0.00 | $83.23 |
| Max drawdown % | 0.0% | 0.0% | 8.2% | 0.0% | 0.0% | 8.2% | 0.0% | 0.0% | 8.2% |
| Sharpe (annualised) | n/a | n/a | -2.92 | n/a | n/a | -3.36 | n/a | n/a | -4.10 |
| Sortino (annualised) | n/a | n/a | -3.02 | n/a | n/a | -3.48 | n/a | n/a | -4.23 |
| Calmar | n/a | n/a | -0.85 | n/a | n/a | -0.85 | n/a | n/a | -0.85 |
| Hit rate (take-profit) | n/a | n/a | 67.7% | n/a | n/a | 67.7% | n/a | n/a | 67.7% |
| Win rate (P&L > 0) | n/a | n/a | 61.3% | n/a | n/a | 61.3% | n/a | n/a | 61.3% |
| Average win | n/a | n/a | $1.58 | n/a | n/a | $1.58 | n/a | n/a | $1.58 |
| Average loss | n/a | n/a | $-5.39 | n/a | n/a | $-5.39 | n/a | n/a | $-5.39 |
| Profit factor | n/a | n/a | 0.46 | n/a | n/a | 0.46 | n/a | n/a | 0.46 |
| Expectancy per lot | n/a | n/a | $-1.12 | n/a | n/a | $-1.12 | n/a | n/a | $-1.12 |
| Shares traded per day | 0.00 | 0.00 | 149.73 | 0.00 | 0.00 | 198.03 | 0.00 | 0.00 | 292.33 |
| Exposure (avg, share of bankroll) | 0.0% | 0.0% | 1.8% | 0.0% | 0.0% | 2.3% | 0.0% | 0.0% | 3.5% |
| Fees paid | $0.00 | $0.00 | $106.94 | $0.00 | $0.00 | $106.94 | $0.00 | $0.00 | $106.94 |
| Exit mix: take_profit | 0.0% | 0.0% | 67.7% | 0.0% | 0.0% | 67.7% | 0.0% | 0.0% | 67.7% |
| Exit mix: stop | 0.0% | 0.0% | 25.8% | 0.0% | 0.0% | 25.8% | 0.0% | 0.0% | 25.8% |
| Exit mix: eod_merge | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% |
| Exit mix: eod_sell | 0.0% | 0.0% | 6.5% | 0.0% | 0.0% | 6.5% | 0.0% | 0.0% | 6.5% |

The oracle sets p_cal to the true label (1 or 0) and runs the same trading rules. Labels describe buying at the untouched best ask, while the backtest's own buys deplete that ask until the book next updates, so later oracle lots fill at worse prices than their label assumed and can still stop out. Take-profit sales also walk the bid book, so large lots can exit below the target. It is an upper bound on what these rules can earn from a perfect signal, not a guaranteed profit.

## Labels (all days)

| outcome | n | base_rate | take_profit | stop | cutoff | median_book_age_s |
|---|---|---|---|---|---|---|
| no | 18924 | 0.037 | 0.037 | 0.060 | 0.903 | 14.515 |
| yes | 18924 | 0.036 | 0.036 | 0.058 | 0.905 | 14.515 |

## Model, per window

### 10-day rolling window (41 test days, 2026-10-08 to 2026-12-04)

| Outcome | Test days | Brier (calibrated) | Brier (base rate) | AUC | Test base rate | Max p_cal |
|---|---|---|---|---|---|---|
| buy yes | 41 | 0.0448 | 0.0465 | n/a | 4.7% | 0.64 |
| buy no | 41 | 0.0539 | 0.0399 | n/a | 4.2% | 0.70 |

- buy yes: Brier 0.0453 (base rate 0.0448), pooled AUC 0.649; 1 minutes at p_cal >= 0.6, precision there 0.0%
- buy no: Brier 0.0544 (base rate 0.0398), pooled AUC 0.434; 124 minutes at p_cal >= 0.6, precision there 0.0%
- Decision outcomes (fill 1.0): below_threshold 29,117, no_edge 125

![calibration](calibration_w10.png)

### 20-day rolling window (31 test days, 2026-10-22 to 2026-12-04)

| Outcome | Test days | Brier (calibrated) | Brier (base rate) | AUC | Test base rate | Max p_cal |
|---|---|---|---|---|---|---|
| buy yes | 31 | 0.0615 | 0.0605 | n/a | 6.2% | 0.53 |
| buy no | 31 | 0.0645 | 0.0517 | n/a | 5.5% | 0.39 |

- buy yes: Brier 0.0621 (base rate 0.0585), pooled AUC 0.617; 0 minutes at p_cal >= 0.6, precision there n/a
- buy no: Brier 0.0655 (base rate 0.0521), pooled AUC 0.422; 0 minutes at p_cal >= 0.6, precision there n/a
- Decision outcomes (fill 1.0): below_threshold 22,022

![calibration](calibration_w20.png)

### 30-day rolling window (21 test days, 2026-11-05 to 2026-12-04)

| Outcome | Test days | Brier (calibrated) | Brier (base rate) | AUC | Test base rate | Max p_cal |
|---|---|---|---|---|---|---|
| buy yes | 21 | 0.0883 | 0.0892 | n/a | 9.3% | 0.56 |
| buy no | 21 | 0.0949 | 0.0769 | n/a | 8.2% | 0.39 |

- buy yes: Brier 0.0899 (base rate 0.0842), pooled AUC 0.594; 0 minutes at p_cal >= 0.6, precision there n/a
- buy no: Brier 0.0971 (base rate 0.0753), pooled AUC 0.369; 0 minutes at p_cal >= 0.6, precision there n/a
- Decision outcomes (fill 1.0): below_threshold 14,802

![calibration](calibration_w30.png)

## Data coverage

# Coverage report 2026-09-22 to 2026-12-04

## Polymarket trades vs nearest Predexon snapshot (same outcome token)

- trades: 1691; snapshot timestamps: yes 2067, no 2067
- trades with a snapshot within 60 s: 1690 (99.9%)
- |gap| quantiles (s): p50=1.7, p90=2.8, p99=3.5, p100=416.0
- |gap| <= 1 s: 480
- |gap| <= 5 s: 1689
- |gap| <= 10 s: 1690
- |gap| <= 30 s: 1690
- |gap| <= 60 s: 1690
- snapshot at or after the trade within 60 s: 165
- gap to nearest snapshot of either token <= 60 s: 1690

### Trades with no snapshot within 60 s (1)

| time | outcome | side | price | size | gap to nearest (s) |
|---|---|---|---|---|---|
| 2026-09-23 20:00:29 ET | yes | sell | 0.200 | 21.50 | 416 |

## Per trading day (market hours, book age on the minute grid 09:30 to last entry)

| date | trades 09:30-16:00 | snapshots 09:30-16:00 | median age (min) | max age (min) |
|---|---|---|---|---|
| 2026-09-22 | 8 | 11 | 34 | 125 |
| 2026-09-23 | 2 | 12 | 36 | 159 |
| 2026-09-24 | 0 | 2 | 119 | 219 |
| 2026-09-25 | 0 | 0 | 965 | 1145 |
| 2026-09-28 | 6 | 8 | 44 | 204 |
| 2026-09-29 | 4 | 4 | 177 | 426 |
| 2026-09-30 | 2 | 4 | 60 | 199 |
| 2026-10-01 | 8 | 11 | 58 | 199 |
| 2026-10-02 | 0 | 2 | 77 | 212 |
| 2026-10-05 | 6 | 7 | 94 | 274 |
| 2026-10-06 | 13 | 17 | 54 | 200 |
| 2026-10-07 | 0 | 36 | 49 | 203 |
| 2026-10-08 | 7 | 14 | 81 | 313 |
| 2026-10-09 | 4 | 9 | 52 | 261 |
| 2026-10-12 | 0 | 0 | 1394 | 1574 |
| 2026-10-13 | 0 | 3 | 225 | 405 |
| 2026-10-14 | 0 | 4 | 58 | 423 |
| 2026-10-15 | 1 | 3 | 81 | 313 |
| 2026-10-16 | 10 | 12 | 60 | 148 |
| 2026-10-19 | 1 | 3 | 73 | 165 |
| 2026-10-20 | 1 | 6 | 29 | 104 |
| 2026-10-21 | 8 | 9 | 51 | 192 |
| 2026-10-22 | 0 | 1 | 171 | 351 |
| 2026-10-23 | 5 | 6 | 79 | 258 |
| 2026-10-26 | 1 | 3 | 109 | 289 |
| 2026-10-27 | 1 | 5 | 67 | 209 |
| 2026-10-28 | 0 | 0 | 320 | 500 |
| 2026-10-29 | 2 | 3 | 90 | 249 |
| 2026-10-30 | 5 | 5 | 63 | 158 |
| 2026-11-02 | 1 | 1 | 180 | 297 |
| 2026-11-03 | 0 | 0 | 265 | 445 |
| 2026-11-04 | 5 | 5 | 136 | 253 |
| 2026-11-05 | 79 | 80 | 8 | 70 |
| 2026-11-06 | 17 | 17 | 16 | 84 |
| 2026-11-09 | 13 | 13 | 44 | 170 |
| 2026-11-10 | 3 | 3 | 156 | 336 |
| 2026-11-11 | 4 | 5 | 54 | 231 |
| 2026-11-12 | 29 | 30 | 39 | 179 |
| 2026-11-13 | 9 | 9 | 42 | 220 |
| 2026-11-16 | 2 | 4 | 61 | 241 |
| 2026-11-17 | 3 | 3 | 119 | 235 |
| 2026-11-18 | 7 | 9 | 48 | 310 |
| 2026-11-19 | 6 | 6 | 51 | 145 |
| 2026-11-20 | 87 | 88 | 7 | 58 |
| 2026-11-23 | 18 | 18 | 16 | 82 |
| 2026-11-24 | 19 | 19 | 18 | 102 |
| 2026-11-25 | 11 | 11 | 25 | 102 |
| 2026-11-27 | 1 | 1 | 91 | 172 |
| 2026-11-30 | 11 | 11 | 31 | 106 |
| 2026-12-01 | 12 | 12 | 55 | 237 |
| 2026-12-02 | 17 | 17 | 39 | 156 |
| 2026-12-03 | 6 | 6 | 61 | 214 |
| 2026-12-04 | 15 | 15 | 21 | 123 |

- book age on the grid: median 62 min, p90 264 min, share older than 15 min 81%
- snapshots (yes) on weekends/holidays: 483

## Alpaca IEX minute mids (09:30 to close)

- trading days loaded: 53 of 53
| symbol | days | minutes missing | stale > 60 s | worst day (stale) | max age (s) |
|---|---|---|---|---|---|
| NVDA | 53 | 0 | 0 | 2026-09-22 (0) | 14 |
| SOXX | 53 | 0 | 0 | 2026-09-25 (0) | 10 |
| TSM | 53 | 0 | 4 | 2026-10-01 (2) | 122 |
| ASML | 53 | 0 | 13 | 2026-12-02 (2) | 93 |
| AVGO | 53 | 0 | 1 | 2026-10-21 (1) | 61 |
| ANET | 53 | 0 | 20 | 2026-10-09 (5) | 120 |
| SMCI | 53 | 0 | 0 | 2026-09-22 (0) | 49 |
| ANT | 11 | 139 | 0 | 2026-11-19 (0) | 49 |
| MSFT | 53 | 0 | 1 | 2026-10-29 (1) | 87 |
| GOOGL | 53 | 0 | 0 | 2026-09-22 (0) | 49 |
| AMZN | 53 | 0 | 0 | 2026-09-22 (0) | 50 |
| META | 53 | 0 | 3 | 2026-10-15 (2) | 76 |
| ORCL | 53 | 0 | 2 | 2026-11-19 (1) | 120 |
| AMD | 53 | 0 | 31 | 2026-10-09 (10) | 201 |
| MU | 53 | 0 | 0 | 2026-09-23 (0) | 42 |
| SMH | 53 | 0 | 0 | 2026-09-25 (0) | 49 |
| QQQ | 53 | 0 | 0 | 2026-09-22 (0) | 49 |
| SPY | 53 | 0 | 0 | 2026-09-22 (0) | 49 |

- symbol-days with no file rows: 42 (symbols: ANT; ANT listed only from 2026-11-19)
- alpaca_mid_1m: 912 symbol-days, 139 minutes missing, 75 minutes with quote older than 60 s


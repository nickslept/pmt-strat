# Maker (resting order) backtest

Generated 2026-12-06 13:28 local. Polymarket books: pmdata.dev (every book change). Trades: Polymarket Data API. Walk-forward test days only, after fees, vs $0 for doing nothing.

## Rules

- Every minute from 09:30 to 15:30 ET, for Yes and No, the model gives P(win | our bid fills). If it is at least the entry threshold and Kelly is positive, we bid at the best bid (after 500 ms latency). The bid keeps its queue place while the best bid stays put; when the best bid moves we cancel and rebid at the back of the new queue. Bids are cancelled at the last entry time.
- A filled piece (partial fills allowed) gets a resting sell at entry + 1¢ (back of that queue, no fee) and a taker stop 6¢ below entry (sells into the bids, taker fee). At 15:50 ET resting sells are cancelled and the usual merge-vs-sell exit runs.
- Queue model: our order joins the back of the queue at its price. Trades at our price use up the shares ahead of us first, then fill us. A trade through our price, or the other side of the book reaching our price, fills us fully. Our orders never change the real book.
- Maker fee: zero. Polymarket's fee page (docs.polymarket.com/trading/fees) says makers are never charged; any maker rebate is left out, which is conservative.
- Sizing: fractional Kelly (0.25) with win = 1¢ and loss = 6¢ + taker fee, max 400 shares per side, minimum 5. With these numbers Kelly is positive only above about 87% win given fill (at a 0.75 entry), so the entry threshold 0.6 rarely binds.
- The oracle uses the true maker label (1-share probe placed that minute) as the probability, and keeps its bid resting while the best bid stays at that price (so a 1-minute label does not cancel it a minute later). It is a ceiling for these rules, not a guarantee: a larger order or a repriced bid can fill at a different time than the probe.

## Cancel rule: proportional (cancels spread evenly through the queue (we move up by our share of each cancel))

39 days, 2026-09-22 to 2026-11-13.

### Maker labels (1-share bid each minute, all days)

| outcome | probes | fill_rate | win_given_fill | stops | cutoffs | markout_1m_c | markout_5m_c | markout_15m_c | markout_60m_c |
|---|---|---|---|---|---|---|---|---|---|
| yes | 14050 | 0.191 | 0.140 | 206 | 2107 | -0.667 | -0.808 | -0.767 | -0.758 |
| no | 14050 | 0.168 | 0.228 | 148 | 1676 | 0.148 | 0.103 | 0.142 | -0.566 |

Markout = mid price N minutes after our bid filled minus our fill price, in cents. Negative means the price tends to move against us right after we are filled (adverse selection).

### Backtest

| Metric | 10-day window | 10-day oracle | 20-day window | 20-day oracle | 30-day window | 30-day oracle |
|---|---|---|---|---|---|---|
| Net P&L | $-9.58 | $-10.02 | $-9.58 | $-10.57 | $-2.83 | $-10.51 |
| P&L per share | -1.20¢ | -0.42¢ | -1.20¢ | -0.45¢ | -0.71¢ | -0.48¢ |
| Lots | 2 | 16 | 2 | 15 | 1 | 12 |
| Days traded / test days | 2 / 27 | 5 / 27 | 2 / 17 | 4 / 17 | 1 / 7 | 3 / 7 |
| Max drawdown | $9.58 | $12.70 | $9.58 | $12.70 | $2.83 | $12.65 |
| Max drawdown % | 1.0% | 1.3% | 1.0% | 1.3% | 0.3% | 1.3% |
| Sharpe (annualised) | -4.06 | -3.13 | -5.16 | -4.19 | -6.00 | -6.55 |
| Sortino (annualised) | -4.00 | -3.21 | -5.05 | -4.27 | -6.00 | -6.62 |
| Calmar | -1.00 | -0.79 | -1.00 | -0.83 | -1.00 | -0.83 |
| Hit rate (take-profit) | 0.0% | 62.5% | 0.0% | 60.0% | 0.0% | 58.3% |
| Win rate (P&L > 0) | 0.0% | 68.8% | 0.0% | 66.7% | 0.0% | 66.7% |
| Average win | n/a | $2.94 | n/a | $3.18 | n/a | $3.90 |
| Average loss | $-4.79 | $-8.47 | $-4.79 | $-8.47 | $-2.83 | $-10.44 |
| Profit factor | 0.00 | 0.76 | 0.00 | 0.75 | 0.00 | 0.75 |
| Expectancy per lot | $-4.79 | $-0.63 | $-4.79 | $-0.70 | $-2.83 | $-0.88 |
| Shares traded per day | 29.63 | 88.71 | 47.06 | 137.65 | 57.14 | 313.81 |
| Exposure (avg, share of bankroll) | 2.3% | 2.7% | 3.7% | 4.2% | 4.4% | 8.9% |
| Fees paid | $5.58 | $5.80 | $5.58 | $5.80 | $2.83 | $5.19 |
| Exit mix: take_profit | 0.0% | 62.5% | 0.0% | 60.0% | 0.0% | 58.3% |
| Exit mix: stop | 0.0% | 12.5% | 0.0% | 13.3% | 0.0% | 16.7% |
| Exit mix: eod_merge | 0.0% | 12.5% | 0.0% | 13.3% | 0.0% | 16.7% |
| Exit mix: eod_sell | 100.0% | 12.5% | 100.0% | 13.3% | 100.0% | 8.3% |

![equity](equity_proportional.png)

### Oracle by position size (10-day window test days)

How much a perfect signal could earn as the position cap grows. Larger orders wait behind more of the queue and need more trading to fill, so profit stops growing quickly.

| max shares per side | net P&L | lots | shares per day |
|---|---|---|---|
| 10 | 1.000 | 10 | 3.704 |
| 25 | 2.256 | 10 | 9.259 |
| 50 | 3.495 | 11 | 17.616 |
| 100 | 3.325 | 11 | 32.616 |
| 400 | -10.018 | 16 | 88.708 |

### 10-day window (27 test days, 2026-10-08 to 2026-11-13)

- buy yes, filled probes only: base rate 18.7%, Brier 0.2113 (base 0.1520), AUC 0.330
- buy no, filled probes only: base rate 24.0%, Brier 0.3424 (base 0.1822), AUC 0.510
- highest predicted P(win | fill): yes 1.00, no 1.00

Decisions (model):

| action | reason | len |
|---|---|---|
| none | below_threshold | 17328 |
| none | no_edge | 1083 |
| keep | None | 911 |
| none | min_order | 169 |
| bid | None | 3 |

Fills and markouts (model):

| outcome | fills | shares | markout_1m_c | markout_5m_c | markout_15m_c | markout_60m_c |
|---|---|---|---|---|---|---|
| no | 2 | 800.000 | 0.500 | 0.500 | 0.500 | 0.250 |

Fills and markouts (oracle):

| outcome | fills | shares | markout_1m_c | markout_5m_c | markout_15m_c | markout_60m_c |
|---|---|---|---|---|---|---|
| yes | 5 | 1005.534 | -0.200 | -0.200 | 0.100 | 0.300 |
| no | 11 | 1389.593 | 0.318 | 0.318 | 0.364 | 0.227 |

Oracle exits:

| exit_reason | rows | shares | pnl |
|---|---|---|---|
| eod_merge | 2 | 121.951 | 0.610 |
| eod_sell | 4 | 513.732 | -7.598 |
| stop | 2 | 265.447 | -17.970 |
| take_profit | 18 | 1493.997 | 14.940 |

### 20-day window (17 test days, 2026-10-22 to 2026-11-13)

- buy yes, filled probes only: base rate 21.3%, Brier 0.2233 (base 0.1675), AUC 0.244
- buy no, filled probes only: base rate 30.1%, Brier 0.4626 (base 0.2105), AUC 0.447
- highest predicted P(win | fill): yes 1.00, no 1.00

Decisions (model):

| action | reason | len |
|---|---|---|
| none | below_threshold | 10611 |
| keep | None | 999 |
| none | no_edge | 490 |
| none | min_order | 169 |
| bid | None | 4 |
| cancel | below_threshold | 1 |

Fills and markouts (model):

| outcome | fills | shares | markout_1m_c | markout_5m_c | markout_15m_c | markout_60m_c |
|---|---|---|---|---|---|---|
| no | 2 | 800.000 | 0.500 | 0.500 | 0.500 | 0.250 |

Fills and markouts (oracle):

| outcome | fills | shares | markout_1m_c | markout_5m_c | markout_15m_c | markout_60m_c |
|---|---|---|---|---|---|---|
| yes | 5 | 1005.534 | -0.200 | -0.200 | 0.100 | 0.300 |
| no | 10 | 1334.593 | 0.300 | 0.300 | 0.350 | 0.200 |

Oracle exits:

| exit_reason | rows | shares | pnl |
|---|---|---|---|
| eod_merge | 2 | 121.951 | 0.610 |
| eod_sell | 4 | 513.732 | -7.598 |
| stop | 2 | 265.447 | -17.970 |
| take_profit | 17 | 1438.997 | 14.390 |

### 30-day window (7 test days, 2026-11-05 to 2026-11-13)

- buy yes, filled probes only: base rate 16.1%, Brier 0.2397 (base 0.1354), AUC 0.231
- buy no, filled probes only: base rate 57.9%, Brier 0.5510 (base 0.2438), AUC 0.500
- highest predicted P(win | fill): yes 1.00, no 1.00

Decisions (model):

| action | reason | len |
|---|---|---|
| none | below_threshold | 4582 |
| keep | None | 356 |
| none | min_order | 59 |
| bid | None | 28 |
| cancel | below_threshold | 23 |
| cancel | no_edge | 4 |
| none | no_edge | 2 |

Fills and markouts (model):

| outcome | fills | shares | markout_1m_c | markout_5m_c | markout_15m_c | markout_60m_c |
|---|---|---|---|---|---|---|
| no | 1 | 400.000 | 1.000 | 1.000 | 1.000 | 0.500 |

Fills and markouts (oracle):

| outcome | fills | shares | markout_1m_c | markout_5m_c | markout_15m_c | markout_60m_c |
|---|---|---|---|---|---|---|
| yes | 4 | 979.893 | -0.375 | -0.375 | 0.000 | 0.250 |
| no | 8 | 1216.812 | 0.250 | 0.250 | 0.312 | 0.125 |

Oracle exits:

| exit_reason | rows | shares | pnl |
|---|---|---|---|
| eod_merge | 2 | 121.951 | 0.610 |
| eod_sell | 2 | 426.656 | -6.981 |
| stop | 2 | 265.447 | -17.970 |
| take_profit | 14 | 1382.651 | 13.827 |

## Cancel rule: none (cancels never move us up (worst case))

39 days, 2026-09-22 to 2026-11-13.

### Maker labels (1-share bid each minute, all days)

| outcome | probes | fill_rate | win_given_fill | stops | cutoffs | markout_1m_c | markout_5m_c | markout_15m_c | markout_60m_c |
|---|---|---|---|---|---|---|---|---|---|
| yes | 14050 | 0.143 | 0.055 | 206 | 1692 | -1.118 | -1.251 | -1.238 | -1.216 |
| no | 14050 | 0.103 | 0.061 | 159 | 1197 | -0.294 | -0.300 | -0.356 | -1.978 |

Markout = mid price N minutes after our bid filled minus our fill price, in cents. Negative means the price tends to move against us right after we are filled (adverse selection).

### Backtest

| Metric | 10-day window | 10-day oracle | 20-day window | 20-day oracle | 30-day window | 30-day oracle |
|---|---|---|---|---|---|---|
| Net P&L | $0.00 | $-18.93 | $0.00 | $-18.93 | $0.00 | $-18.93 |
| P&L per share | n/a | -1.58¢ | n/a | -1.58¢ | n/a | -1.58¢ |
| Lots | 0 | 4 | 0 | 4 | 0 | 4 |
| Days traded / test days | 0 / 27 | 1 / 27 | 0 / 17 | 1 / 17 | 0 / 7 | 1 / 7 |
| Max drawdown | $0.00 | $18.93 | $0.00 | $18.93 | $0.00 | $18.93 |
| Max drawdown % | 0.0% | 1.9% | 0.0% | 1.9% | 0.0% | 1.9% |
| Sharpe (annualised) | n/a | -3.06 | n/a | -3.85 | n/a | -6.00 |
| Sortino (annualised) | n/a | -3.06 | n/a | -3.85 | n/a | -6.00 |
| Calmar | n/a | -1.00 | n/a | -1.00 | n/a | -1.00 |
| Hit rate (take-profit) | n/a | 50.0% | n/a | 50.0% | n/a | 50.0% |
| Win rate (P&L > 0) | n/a | 50.0% | n/a | 50.0% | n/a | 50.0% |
| Average win | n/a | $4.00 | n/a | $4.00 | n/a | $4.00 |
| Average loss | n/a | $-13.46 | n/a | $-13.46 | n/a | $-13.46 |
| Profit factor | n/a | 0.30 | n/a | 0.30 | n/a | 0.30 |
| Expectancy per lot | n/a | $-4.73 | n/a | $-4.73 | n/a | $-4.73 |
| Shares traded per day | 0.00 | 44.44 | 0.00 | 70.59 | 0.00 | 171.43 |
| Exposure (avg, share of bankroll) | 0.0% | 1.0% | 0.0% | 1.7% | 0.0% | 4.0% |
| Fees paid | $0.00 | $3.06 | $0.00 | $3.06 | $0.00 | $3.06 |
| Exit mix: take_profit | 0.0% | 50.0% | 0.0% | 50.0% | 0.0% | 50.0% |
| Exit mix: stop | 0.0% | 50.0% | 0.0% | 50.0% | 0.0% | 50.0% |
| Exit mix: eod_merge | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% |
| Exit mix: eod_sell | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% |

![equity](equity_none.png)

### Oracle by position size (10-day window test days)

How much a perfect signal could earn as the position cap grows. Larger orders wait behind more of the queue and need more trading to fill, so profit stops growing quickly.

| max shares per side | net P&L | lots | shares per day |
|---|---|---|---|
| 10 | -0.324 | 3 | 1.111 |
| 25 | -1.039 | 3 | 2.778 |
| 50 | -2.232 | 3 | 5.556 |
| 100 | -4.617 | 3 | 11.111 |
| 400 | -18.925 | 4 | 44.444 |

### 10-day window (27 test days, 2026-10-08 to 2026-11-13)

- buy yes, filled probes only: base rate 7.7%, Brier 0.1060 (base 0.0709), AUC 0.281
- buy no, filled probes only: base rate 7.5%, Brier 0.0748 (base 0.0692), AUC 0.500
- highest predicted P(win | fill): yes 0.31, no 0.25

Decisions (model):

| action | reason | len |
|---|---|---|
| none | below_threshold | 19494 |

Fills and markouts (oracle):

| outcome | fills | shares | markout_1m_c | markout_5m_c | markout_15m_c | markout_60m_c |
|---|---|---|---|---|---|---|
| yes | 1 | 400.000 | -3.000 | -3.000 | -1.500 | -0.500 |
| no | 3 | 800.000 | -0.167 | -0.167 | -0.333 | -0.833 |

Oracle exits:

| exit_reason | rows | shares | pnl |
|---|---|---|---|
| stop | 2 | 398.031 | -26.945 |
| take_profit | 3 | 801.969 | 8.020 |

### 20-day window (17 test days, 2026-10-22 to 2026-11-13)

- buy yes, filled probes only: base rate 8.8%, Brier 0.1221 (base 0.0806), AUC 0.244
- buy no, filled probes only: base rate 12.3%, Brier 0.1229 (base 0.1078), AUC 0.500
- highest predicted P(win | fill): yes 0.31, no 0.25

Decisions (model):

| action | reason | len |
|---|---|---|
| none | below_threshold | 12274 |

Fills and markouts (oracle):

| outcome | fills | shares | markout_1m_c | markout_5m_c | markout_15m_c | markout_60m_c |
|---|---|---|---|---|---|---|
| yes | 1 | 400.000 | -3.000 | -3.000 | -1.500 | -0.500 |
| no | 3 | 800.000 | -0.167 | -0.167 | -0.333 | -0.833 |

Oracle exits:

| exit_reason | rows | shares | pnl |
|---|---|---|---|
| stop | 2 | 398.031 | -26.945 |
| take_profit | 3 | 801.969 | 8.020 |

### 30-day window (7 test days, 2026-11-05 to 2026-11-13)

- buy yes, filled probes only: base rate 10.2%, Brier 0.1402 (base 0.0912), AUC 0.202
- buy no, filled probes only: base rate 18.9%, Brier 0.1892 (base 0.1534), AUC 0.500
- highest predicted P(win | fill): yes 0.31, no 0.25

Decisions (model):

| action | reason | len |
|---|---|---|
| none | below_threshold | 5054 |

Fills and markouts (oracle):

| outcome | fills | shares | markout_1m_c | markout_5m_c | markout_15m_c | markout_60m_c |
|---|---|---|---|---|---|---|
| yes | 1 | 400.000 | -3.000 | -3.000 | -1.500 | -0.500 |
| no | 3 | 800.000 | -0.167 | -0.167 | -0.333 | -0.833 |

Oracle exits:

| exit_reason | rows | shares | pnl |
|---|---|---|---|
| stop | 2 | 398.031 | -26.945 |
| take_profit | 3 | 801.969 | 8.020 |

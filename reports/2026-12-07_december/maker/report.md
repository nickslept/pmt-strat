# Maker (resting order) backtest

Generated 2026-12-07 02:58 local. Polymarket books: pmdata.dev (every book change). Trades: Polymarket Data API. Walk-forward test days only, after fees, vs $0 for doing nothing.

## Rules

- Every minute from 09:30 to 15:30 ET, for Yes and No, the model gives P(win | our bid fills). If it is at least the entry threshold and Kelly is positive, we bid at the best bid (after 500 ms latency). The bid keeps its queue place while the best bid stays put; when the best bid moves we cancel and rebid at the back of the new queue. Bids are cancelled at the last entry time.
- A filled piece (partial fills allowed) gets a resting sell at entry + 1¢ (back of that queue, no fee) and a taker stop 6¢ below entry (sells into the bids, taker fee). At 15:50 ET resting sells are cancelled and the usual merge-vs-sell exit runs.
- Queue model: our order joins the back of the queue at its price. Trades at our price use up the shares ahead of us first, then fill us. A trade through our price, or the other side of the book reaching our price, fills us fully. Our orders never change the real book.
- Maker fee: zero. Polymarket's fee page (docs.polymarket.com/trading/fees) says makers are never charged; any maker rebate is left out, which is conservative.
- Sizing: fractional Kelly (0.25) with win = 1¢ and loss = 6¢ + taker fee, max 400 shares per side, minimum 5. With these numbers Kelly is positive only above about 87% win given fill (at a 0.75 entry), so the entry threshold 0.6 rarely binds.
- The oracle uses the true maker label (1-share probe placed that minute) as the probability, and keeps its bid resting while the best bid stays at that price (so a 1-minute label does not cancel it a minute later). It is a ceiling for these rules, not a guarantee: a larger order or a repriced bid can fill at a different time than the probe.

## Cancel rule: proportional (cancels spread evenly through the queue (we move up by our share of each cancel))

170 days, 2026-03-16 to 2026-11-13.

### Maker labels (1-share bid each minute, all days)

| outcome | probes | fill_rate | win_given_fill | stops | cutoffs | markout_1m_c | markout_5m_c | markout_15m_c | markout_60m_c |
|---|---|---|---|---|---|---|---|---|---|
| yes | 61370 | 0.233 | 0.214 | 161 | 11070 | 0.214 | 0.167 | 0.111 | 0.023 |
| no | 61370 | 0.227 | 0.190 | 1029 | 10237 | -0.146 | -0.183 | -0.129 | -0.035 |

Markout = mid price N minutes after our bid filled minus our fill price, in cents. Negative means the price tends to move against us right after we are filled (adverse selection).

### Backtest

| Metric | 10-day window | 10-day oracle | 20-day window | 20-day oracle | 30-day window | 30-day oracle |
|---|---|---|---|---|---|---|
| Net P&L | $-233.53 | $157.13 | $-226.12 | $140.02 | $-232.18 | $132.02 |
| P&L per share | -2.77¢ | 0.96¢ | -2.68¢ | 0.96¢ | -2.63¢ | 0.95¢ |
| Lots | 33 | 61 | 30 | 52 | 34 | 50 |
| Days traded / test days | 18 / 158 | 34 / 158 | 15 / 148 | 31 / 148 | 16 / 138 | 29 / 138 |
| Max drawdown | $246.31 | $0.00 | $242.16 | $0.00 | $244.77 | $0.00 |
| Max drawdown % | 24.3% | 0.0% | 23.8% | 0.0% | 24.2% | 0.0% |
| Sharpe (annualised) | -2.13 | 5.92 | -2.12 | 6.23 | -2.25 | 6.16 |
| Sortino (annualised) | -2.12 | n/a | -2.12 | n/a | -2.25 | n/a |
| Calmar | -0.96 | n/a | -0.95 | n/a | -0.96 | n/a |
| Hit rate (take-profit) | 36.4% | 96.7% | 43.3% | 96.2% | 47.1% | 96.0% |
| Win rate (P&L > 0) | 39.4% | 96.7% | 43.3% | 96.2% | 47.1% | 96.0% |
| Average win | $2.15 | $2.70 | $2.50 | $2.85 | $2.19 | $2.80 |
| Average loss | $-13.08 | $-1.21 | $-15.21 | $-1.21 | $-14.84 | $-1.21 |
| Profit factor | 0.11 | 65.86 | 0.13 | 58.80 | 0.13 | 55.50 |
| Expectancy per lot | $-7.08 | $2.58 | $-7.54 | $2.69 | $-6.83 | $2.64 |
| Shares traded per day | 53.35 | 103.52 | 57.11 | 98.96 | 63.92 | 100.33 |
| Exposure (avg, share of bankroll) | 1.3% | 1.1% | 1.1% | 1.0% | 1.3% | 1.1% |
| Fees paid | $28.91 | $2.34 | $26.67 | $2.34 | $28.11 | $2.34 |
| Exit mix: take_profit | 36.4% | 96.7% | 43.3% | 96.2% | 47.1% | 96.0% |
| Exit mix: stop | 12.1% | 0.0% | 13.3% | 0.0% | 11.8% | 0.0% |
| Exit mix: eod_merge | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% |
| Exit mix: eod_sell | 51.5% | 3.3% | 43.3% | 3.8% | 41.2% | 4.0% |

![equity](equity_proportional.png)

### Oracle by position size (10-day window test days)

How much a perfect signal could earn as the position cap grows. Larger orders wait behind more of the queue and need more trading to fill, so profit stops growing quickly.

| max shares per side | net P&L | lots | shares per day |
|---|---|---|---|
| 10 | 5.067 | 58 | 3.220 |
| 25 | 12.027 | 60 | 7.625 |
| 50 | 23.049 | 60 | 14.601 |
| 100 | 42.749 | 61 | 27.572 |
| 400 | 157.128 | 61 | 103.521 |

### 10-day window (158 test days, 2026-04-01 to 2026-11-13)

- buy yes, filled probes only: base rate 21.7%, Brier 0.2427 (base 0.1698), AUC 0.545
- buy no, filled probes only: base rate 20.4%, Brier 0.2992 (base 0.1626), AUC 0.564
- highest predicted P(win | fill): yes 1.00, no 1.00

Decisions (model):

| action | reason | len |
|---|---|---|
| none | below_threshold | 96107 |
| keep | None | 11220 |
| none | no_edge | 4053 |
| none | min_order | 1880 |
| reprice | None | 561 |
| bid | None | 153 |
| cancel | no_edge | 54 |
| cancel | below_threshold | 48 |

Fills and markouts (model):

| outcome | fills | shares | markout_1m_c | markout_5m_c | markout_15m_c | markout_60m_c |
|---|---|---|---|---|---|---|
| yes | 14 | 3603.564 | 0.643 | 0.496 | 0.493 | 0.436 |
| no | 19 | 4825.830 | 0.097 | 0.303 | 0.563 | 1.179 |

Fills and markouts (oracle):

| outcome | fills | shares | markout_1m_c | markout_5m_c | markout_15m_c | markout_60m_c |
|---|---|---|---|---|---|---|
| yes | 34 | 9243.847 | 1.232 | 1.249 | 1.224 | 0.976 |
| no | 27 | 7112.488 | 0.835 | 0.952 | 1.139 | 1.652 |

Oracle exits:

| exit_reason | rows | shares | pnl |
|---|---|---|---|
| eod_sell | 2 | 351.258 | -2.922 |
| take_profit | 60 | 16005.078 | 160.051 |

### 20-day window (148 test days, 2026-04-16 to 2026-11-13)

- buy yes, filled probes only: base rate 22.2%, Brier 0.2408 (base 0.1726), AUC 0.553
- buy no, filled probes only: base rate 18.7%, Brier 0.2774 (base 0.1518), AUC 0.549
- highest predicted P(win | fill): yes 1.00, no 1.00

Decisions (model):

| action | reason | len |
|---|---|---|
| none | below_threshold | 92548 |
| keep | None | 8082 |
| none | no_edge | 3834 |
| none | min_order | 1671 |
| reprice | None | 455 |
| bid | None | 153 |
| cancel | below_threshold | 57 |
| cancel | no_edge | 56 |

Fills and markouts (model):

| outcome | fills | shares | markout_1m_c | markout_5m_c | markout_15m_c | markout_60m_c |
|---|---|---|---|---|---|---|
| yes | 16 | 4002.878 | 0.516 | 0.569 | 0.566 | 0.578 |
| no | 14 | 4450.000 | 0.014 | 0.293 | 0.636 | 1.443 |

Fills and markouts (oracle):

| outcome | fills | shares | markout_1m_c | markout_5m_c | markout_15m_c | markout_60m_c |
|---|---|---|---|---|---|---|
| yes | 30 | 8418.019 | 1.318 | 1.318 | 1.058 | 0.760 |
| no | 22 | 6227.703 | 1.143 | 1.280 | 1.636 | 2.189 |

Oracle exits:

| exit_reason | rows | shares | pnl |
|---|---|---|---|
| eod_sell | 2 | 351.258 | -2.922 |
| take_profit | 51 | 14294.464 | 142.945 |

### 30-day window (138 test days, 2026-04-30 to 2026-11-13)

- buy yes, filled probes only: base rate 22.9%, Brier 0.2440 (base 0.1765), AUC 0.578
- buy no, filled probes only: base rate 19.9%, Brier 0.2880 (base 0.1594), AUC 0.576
- highest predicted P(win | fill): yes 1.00, no 1.00

Decisions (model):

| action | reason | len |
|---|---|---|
| none | below_threshold | 85318 |
| keep | None | 7850 |
| none | no_edge | 3658 |
| none | min_order | 1997 |
| reprice | None | 472 |
| bid | None | 193 |
| cancel | no_edge | 110 |
| cancel | below_threshold | 38 |

Fills and markouts (model):

| outcome | fills | shares | markout_1m_c | markout_5m_c | markout_15m_c | markout_60m_c |
|---|---|---|---|---|---|---|
| yes | 17 | 3942.878 | 0.800 | 0.874 | 0.600 | 0.641 |
| no | 17 | 4878.197 | 0.362 | 0.568 | 0.591 | 1.176 |

Fills and markouts (oracle):

| outcome | fills | shares | markout_1m_c | markout_5m_c | markout_15m_c | markout_60m_c |
|---|---|---|---|---|---|---|
| yes | 28 | 7618.019 | 1.391 | 1.393 | 1.109 | 0.811 |
| no | 22 | 6227.703 | 1.143 | 1.280 | 1.636 | 2.189 |

Oracle exits:

| exit_reason | rows | shares | pnl |
|---|---|---|---|
| eod_sell | 2 | 351.258 | -2.922 |
| take_profit | 49 | 13494.464 | 134.945 |

## Cancel rule: none (cancels never move us up (worst case))

170 days, 2026-03-16 to 2026-11-13.

### Maker labels (1-share bid each minute, all days)

| outcome | probes | fill_rate | win_given_fill | stops | cutoffs | markout_1m_c | markout_5m_c | markout_15m_c | markout_60m_c |
|---|---|---|---|---|---|---|---|---|---|
| yes | 61370 | 0.220 | 0.195 | 163 | 10692 | 0.168 | 0.120 | 0.059 | -0.028 |
| no | 61370 | 0.211 | 0.174 | 1062 | 9614 | -0.217 | -0.256 | -0.192 | -0.098 |

Markout = mid price N minutes after our bid filled minus our fill price, in cents. Negative means the price tends to move against us right after we are filled (adverse selection).

### Backtest

| Metric | 10-day window | 10-day oracle | 20-day window | 20-day oracle | 30-day window | 30-day oracle |
|---|---|---|---|---|---|---|
| Net P&L | $-275.50 | $156.00 | $-240.15 | $139.17 | $-244.41 | $131.17 |
| P&L per share | -3.10¢ | 0.96¢ | -2.82¢ | 0.96¢ | -2.64¢ | 0.95¢ |
| Lots | 29 | 51 | 27 | 43 | 26 | 41 |
| Days traded / test days | 17 / 158 | 31 / 158 | 15 / 148 | 28 / 148 | 16 / 138 | 26 / 138 |
| Max drawdown | $275.50 | $0.00 | $240.15 | $0.00 | $244.41 | $0.00 |
| Max drawdown % | 27.6% | 0.0% | 24.0% | 0.0% | 24.4% | 0.0% |
| Sharpe (annualised) | -2.42 | 5.90 | -2.23 | 6.20 | -2.35 | 6.13 |
| Sortino (annualised) | -2.41 | n/a | -2.23 | n/a | -2.34 | n/a |
| Calmar | -1.00 | n/a | -1.00 | n/a | -1.00 | n/a |
| Hit rate (take-profit) | 37.9% | 98.0% | 40.7% | 97.7% | 42.3% | 97.6% |
| Win rate (P&L > 0) | 37.9% | 98.0% | 40.7% | 97.7% | 42.3% | 97.6% |
| Average win | $2.95 | $3.17 | $2.95 | $3.37 | $3.32 | $3.34 |
| Average loss | $-17.11 | $-2.41 | $-17.04 | $-2.41 | $-18.73 | $-2.41 |
| Profit factor | 0.11 | 65.62 | 0.12 | 58.65 | 0.13 | 55.33 |
| Expectancy per lot | $-9.50 | $3.06 | $-8.89 | $3.24 | $-9.40 | $3.20 |
| Shares traded per day | 56.18 | 102.79 | 57.49 | 98.37 | 67.03 | 99.70 |
| Exposure (avg, share of bankroll) | 0.9% | 1.1% | 0.9% | 1.0% | 1.1% | 1.0% |
| Fees paid | $31.30 | $2.34 | $27.69 | $2.34 | $28.96 | $2.34 |
| Exit mix: take_profit | 37.9% | 98.0% | 40.7% | 97.7% | 42.3% | 97.6% |
| Exit mix: stop | 17.2% | 0.0% | 14.8% | 0.0% | 15.4% | 0.0% |
| Exit mix: eod_merge | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% |
| Exit mix: eod_sell | 44.8% | 2.0% | 44.4% | 2.3% | 42.3% | 2.4% |

![equity](equity_none.png)

### Oracle by position size (10-day window test days)

How much a perfect signal could earn as the position cap grows. Larger orders wait behind more of the queue and need more trading to fill, so profit stops growing quickly.

| max shares per side | net P&L | lots | shares per day |
|---|---|---|---|
| 10 | 4.496 | 49 | 2.845 |
| 25 | 11.096 | 50 | 7.023 |
| 50 | 21.915 | 51 | 13.870 |
| 100 | 41.622 | 51 | 26.845 |
| 400 | 156.001 | 51 | 102.794 |

### 10-day window (158 test days, 2026-04-01 to 2026-11-13)

- buy yes, filled probes only: base rate 21.1%, Brier 0.2590 (base 0.1667), AUC 0.519
- buy no, filled probes only: base rate 18.7%, Brier 0.2652 (base 0.1520), AUC 0.593
- highest predicted P(win | fill): yes 1.00, no 1.00

Decisions (model):

| action | reason | len |
|---|---|---|
| none | below_threshold | 96509 |
| keep | None | 11255 |
| none | no_edge | 3746 |
| none | min_order | 1762 |
| reprice | None | 679 |
| bid | None | 88 |
| cancel | no_edge | 21 |
| cancel | below_threshold | 16 |

Fills and markouts (model):

| outcome | fills | shares | markout_1m_c | markout_5m_c | markout_15m_c | markout_60m_c |
|---|---|---|---|---|---|---|
| yes | 14 | 4801.731 | 0.618 | 0.600 | 0.264 | -0.468 |
| no | 15 | 4074.493 | -0.083 | 0.183 | 0.520 | 1.307 |

Fills and markouts (oracle):

| outcome | fills | shares | markout_1m_c | markout_5m_c | markout_15m_c | markout_60m_c |
|---|---|---|---|---|---|---|
| yes | 28 | 9202.182 | 1.061 | 1.100 | 1.087 | 0.777 |
| no | 23 | 7039.335 | 0.735 | 0.885 | 1.096 | 1.602 |

Oracle exits:

| exit_reason | rows | shares | pnl |
|---|---|---|---|
| eod_sell | 1 | 350.000 | -2.914 |
| take_profit | 51 | 15891.517 | 158.915 |

### 20-day window (148 test days, 2026-04-16 to 2026-11-13)

- buy yes, filled probes only: base rate 21.6%, Brier 0.2579 (base 0.1695), AUC 0.551
- buy no, filled probes only: base rate 16.7%, Brier 0.2423 (base 0.1390), AUC 0.588
- highest predicted P(win | fill): yes 1.00, no 1.00

Decisions (model):

| action | reason | len |
|---|---|---|
| none | below_threshold | 93091 |
| keep | None | 8229 |
| none | no_edge | 3151 |
| none | min_order | 1635 |
| reprice | None | 543 |
| bid | None | 125 |
| cancel | no_edge | 54 |
| cancel | below_threshold | 28 |

Fills and markouts (model):

| outcome | fills | shares | markout_1m_c | markout_5m_c | markout_15m_c | markout_60m_c |
|---|---|---|---|---|---|---|
| yes | 15 | 4458.886 | 0.510 | 0.530 | 0.493 | 0.537 |
| no | 12 | 4050.000 | -0.204 | 0.129 | 0.537 | 1.487 |

Fills and markouts (oracle):

| outcome | fills | shares | markout_1m_c | markout_5m_c | markout_15m_c | markout_60m_c |
|---|---|---|---|---|---|---|
| yes | 25 | 8402.061 | 1.128 | 1.148 | 0.864 | 0.500 |
| no | 18 | 6156.689 | 1.083 | 1.267 | 1.692 | 2.244 |

Oracle exits:

| exit_reason | rows | shares | pnl |
|---|---|---|---|
| eod_sell | 1 | 350.000 | -2.914 |
| take_profit | 43 | 14208.750 | 142.087 |

### 30-day window (138 test days, 2026-04-30 to 2026-11-13)

- buy yes, filled probes only: base rate 22.1%, Brier 0.2580 (base 0.1724), AUC 0.555
- buy no, filled probes only: base rate 17.9%, Brier 0.2697 (base 0.1467), AUC 0.579
- highest predicted P(win | fill): yes 1.00, no 1.00

Decisions (model):

| action | reason | len |
|---|---|---|
| none | below_threshold | 85420 |
| keep | None | 8553 |
| none | no_edge | 2736 |
| none | min_order | 2013 |
| reprice | None | 520 |
| bid | None | 220 |
| cancel | below_threshold | 89 |
| cancel | no_edge | 84 |
| cancel | min_order | 1 |

Fills and markouts (model):

| outcome | fills | shares | markout_1m_c | markout_5m_c | markout_15m_c | markout_60m_c |
|---|---|---|---|---|---|---|
| yes | 12 | 4399.571 | 0.608 | 0.517 | 0.400 | 0.262 |
| no | 14 | 4850.000 | 0.021 | 0.307 | 0.325 | 0.768 |

Fills and markouts (oracle):

| outcome | fills | shares | markout_1m_c | markout_5m_c | markout_15m_c | markout_60m_c |
|---|---|---|---|---|---|---|
| yes | 23 | 7602.061 | 1.200 | 1.224 | 0.909 | 0.539 |
| no | 18 | 6156.689 | 1.083 | 1.267 | 1.692 | 2.244 |

Oracle exits:

| exit_reason | rows | shares | pnl |
|---|---|---|---|
| eod_sell | 1 | 350.000 | -2.914 |
| take_profit | 41 | 13408.750 | 134.087 |

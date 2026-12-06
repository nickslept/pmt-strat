# Midpoint-move regression: backtest report

Generated 2026-12-06 16:10 local. Market: AI bubble burst by June 30, 2027? (tick 0.01). Data 2026-09-22 to 2026-11-13 (39 trading days with features). Books: pmdata only. Stocks: Alpaca IEX midpoint. All numbers are walk-forward test days only, after taker fees.

Model: XGBoost regressor on the existing feature table predicting the Yes midpoint move over the horizon (objective reg:squarederror); rolling windows, 2 calibration days (linear rescale for `pred_cal`), 1 test day per fold.

Rule: every minute 09:30 to 15:30, buy 50 shares of Yes if predicted move minus round-trip cost (Yes spread + taker fees at ask and bid) exceeds the margin, or No if the predicted down move does; exit at the horizon (selling into the bids), the 6c stop, or the 15:50 exit. Max 400 shares per side, latency 500 ms. The oracle row uses the actual move as the prediction (upper bound of this rule).

## Summary

- **No predictive power.** Pooled out-of-sample correlation of predicted vs actual move is between -0.07 and +0.04 for every horizon and window, and R2 vs "no move" is negative everywhere (raw -0.2 to -3.1, calibrated about -0.03 to -0.25). Sign hit rates are 38-53%, i.e. a coin flip. Training on targets clipped at 2c (`report_clip2c.md`) changes nothing.
- **The moves are too small for the cost.** In 87-94% of minutes the Yes midpoint does not move at all over the horizon; the mean absolute move is 0.09c (15 min) to 0.26c (60 min), while a round trip costs about 3-5c (spread plus taker fees). Only 0.6-2% of minutes see a move of 3c or more.
- **Backtest: losses when it trades.** Most configurations never clear the cost and make no trades. The ones that trade lose $3 to $102 (raw predictions, margin 0), every trade a loser, almost all on a single day.
- **Upper bound is about $28.** With perfect foresight of the move this rule makes at most +$28 over the test days, and all of it on Nov 5. Without that day the oracle makes $0 or loses a few dollars. (Sep 22, the other jump day, falls in training windows, not test days.)

Same conclusion as the taker and maker runs: on the June market, the midpoint barely moves between jump days, so no every-minute rule can cover a 3c+ round trip.

## How big are the moves

| Horizon | Minutes | No move | Mean abs move | 95th pct abs | Abs move >= 2c | >= 3c |
|---|---|---|---|---|---|---|
| 15 min | 14050 | 94.3% | 0.09c | 0.50c | 1.2% | 0.6% |
| 30 min | 14050 | 91.3% | 0.15c | 0.50c | 2.1% | 1.2% |
| 60 min | 14050 | 87.0% | 0.26c | 1.00c | 3.7% | 2.0% |

## Out-of-sample fit (predicted vs actual move)

R2 vs zero = skill over predicting no move; R2 = usual R2 around the test mean; sign hit = predicted direction right, over minutes with a nonzero move.

| Horizon | Window | Pred | Test days | Corr | Mean daily corr | Spearman | R2 vs zero | R2 | Sign hit |
|---|---|---|---|---|---|---|---|---|---|
| 15 | 10 | pred_raw | 27 | -0.004 | 0.012 | 0.004 | -1.173 | -1.173 | 51.7% |
| 15 | 10 | pred_cal | 27 | -0.026 | -0.028 | -0.062 | -0.026 | -0.026 | 23.9% |
| 15 | 20 | pred_raw | 17 | -0.012 | 0.068 | 0.005 | -1.085 | -1.085 | 53.0% |
| 15 | 20 | pred_cal | 17 | -0.067 | 0.090 | -0.102 | -0.031 | -0.031 | 15.5% |
| 15 | 30 | pred_raw | 7 | 0.037 | 0.023 | -0.042 | -3.134 | -3.135 | 37.9% |
| 15 | 30 | pred_cal | 7 | 0.011 | 0.058 | 0.005 | -0.436 | -0.437 | 24.3% |
| 30 | 10 | pred_raw | 27 | 0.042 | 0.152 | 0.013 | -0.701 | -0.701 | 48.2% |
| 30 | 10 | pred_cal | 27 | -0.033 | 0.195 | 0.014 | -0.098 | -0.098 | 41.8% |
| 30 | 20 | pred_raw | 17 | -0.024 | 0.104 | -0.036 | -1.690 | -1.691 | 42.4% |
| 30 | 20 | pred_cal | 17 | -0.083 | 0.142 | -0.109 | -0.058 | -0.058 | 23.6% |
| 30 | 30 | pred_raw | 7 | -0.066 | 0.065 | -0.051 | -0.444 | -0.445 | 50.9% |
| 30 | 30 | pred_cal | 7 | -0.076 | 0.069 | -0.084 | -0.062 | -0.062 | 23.2% |
| 60 | 10 | pred_raw | 27 | 0.040 | 0.176 | -0.001 | -0.891 | -0.891 | 46.4% |
| 60 | 10 | pred_cal | 27 | -0.029 | 0.169 | 0.027 | -0.083 | -0.083 | 43.3% |
| 60 | 20 | pred_raw | 17 | 0.001 | 0.038 | -0.068 | -0.916 | -0.918 | 40.5% |
| 60 | 20 | pred_cal | 17 | -0.044 | 0.122 | -0.064 | -0.141 | -0.142 | 36.8% |
| 60 | 30 | pred_raw | 7 | -0.049 | -0.151 | -0.153 | -0.202 | -0.203 | 41.9% |
| 60 | 30 | pred_cal | 7 | -0.111 | -0.076 | -0.153 | -0.248 | -0.249 | 37.3% |

## Backtests

| Horizon | Window | Pred | Margin | Lots | Days traded | Net P&L | P&L w/o best 2 days | Best days | P&L/share | Win rate | Fees | Max DD | Peak capital | Exits |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 15 | 10 | pred_raw | 0c | 0 | 0/27 | $0.00 | $0.00 | none | n/a | n/a | $0.00 | $0.00 | $0.00 |  |
| 15 | 10 | pred_cal | 0c | 0 | 0/27 | $0.00 | $0.00 | none | n/a | n/a | $0.00 | $0.00 | $0.00 |  |
| 15 | 10 | oracle | 0c | 26 | 2/27 | $13.61 | $-2.91 | 2026-11-05 $+16.52 | 1.05c | 69.2% | $18.12 | $2.91 | $308.00 | horizon 100% |
| 15 | 10 | pred_raw | 1c | 0 | 0/27 | $0.00 | $0.00 | none | n/a | n/a | $0.00 | $0.00 | $0.00 |  |
| 15 | 10 | pred_cal | 1c | 0 | 0/27 | $0.00 | $0.00 | none | n/a | n/a | $0.00 | $0.00 | $0.00 |  |
| 15 | 10 | oracle | 1c | 16 | 1/27 | $20.03 | $0.00 | 2026-11-05 $+20.03 | 2.50c | 100.0% | $10.97 | $0.00 | $308.00 | horizon 100% |
| 15 | 20 | pred_raw | 0c | 0 | 0/17 | $0.00 | $0.00 | none | n/a | n/a | $0.00 | $0.00 | $0.00 |  |
| 15 | 20 | pred_cal | 0c | 0 | 0/17 | $0.00 | $0.00 | none | n/a | n/a | $0.00 | $0.00 | $0.00 |  |
| 15 | 20 | oracle | 0c | 21 | 1/17 | $16.52 | $0.00 | 2026-11-05 $+16.52 | 1.57c | 85.7% | $14.82 | $0.00 | $308.00 | horizon 100% |
| 15 | 20 | pred_raw | 1c | 0 | 0/17 | $0.00 | $0.00 | none | n/a | n/a | $0.00 | $0.00 | $0.00 |  |
| 15 | 20 | pred_cal | 1c | 0 | 0/17 | $0.00 | $0.00 | none | n/a | n/a | $0.00 | $0.00 | $0.00 |  |
| 15 | 20 | oracle | 1c | 16 | 1/17 | $20.03 | $0.00 | 2026-11-05 $+20.03 | 2.50c | 100.0% | $10.97 | $0.00 | $308.00 | horizon 100% |
| 15 | 30 | pred_raw | 0c | 147 | 1/7 | $-101.62 | $-101.62 | none | -2.46c | 9.5% | $61.82 | $101.62 | $344.30 | horizon 100% |
| 15 | 30 | pred_cal | 0c | 0 | 0/7 | $0.00 | $0.00 | none | n/a | n/a | $0.00 | $0.00 | $0.00 |  |
| 15 | 30 | oracle | 0c | 21 | 1/7 | $16.52 | $0.00 | 2026-11-05 $+16.52 | 1.57c | 85.7% | $14.82 | $0.00 | $308.00 | horizon 100% |
| 15 | 30 | pred_raw | 1c | 62 | 1/7 | $-86.55 | $-86.55 | none | -2.84c | 0.0% | $46.35 | $86.55 | $337.50 | horizon 100% |
| 15 | 30 | pred_cal | 1c | 0 | 0/7 | $0.00 | $0.00 | none | n/a | n/a | $0.00 | $0.00 | $0.00 |  |
| 15 | 30 | oracle | 1c | 16 | 1/7 | $20.03 | $0.00 | 2026-11-05 $+20.03 | 2.50c | 100.0% | $10.97 | $0.00 | $308.00 | horizon 100% |
| 30 | 10 | pred_raw | 0c | 20 | 1/27 | $-18.83 | $-18.83 | none | -1.88c | 0.0% | $11.83 | $18.83 | $73.50 | eod_sell 15%, horizon 85% |
| 30 | 10 | pred_cal | 0c | 0 | 0/27 | $0.00 | $0.00 | none | n/a | n/a | $0.00 | $0.00 | $0.00 |  |
| 30 | 10 | oracle | 0c | 32 | 2/27 | $21.73 | $-3.82 | 2026-11-05 $+25.55 | 1.36c | 65.6% | $22.56 | $3.82 | $316.00 | eod_sell 6%, horizon 94% |
| 30 | 10 | pred_raw | 1c | 3 | 1/27 | $-2.75 | $-2.75 | none | -1.83c | 0.0% | $1.75 | $2.75 | $27.00 | horizon 100% |
| 30 | 10 | pred_cal | 1c | 0 | 0/27 | $0.00 | $0.00 | none | n/a | n/a | $0.00 | $0.00 | $0.00 |  |
| 30 | 10 | oracle | 1c | 17 | 1/27 | $26.88 | $0.00 | 2026-11-05 $+26.88 | 3.36c | 100.0% | $11.12 | $0.00 | $301.00 | horizon 100% |
| 30 | 20 | pred_raw | 0c | 18 | 1/17 | $-22.68 | $-22.68 | none | -2.52c | 0.0% | $13.68 | $22.68 | $337.50 | horizon 100% |
| 30 | 20 | pred_cal | 0c | 0 | 0/17 | $0.00 | $0.00 | none | n/a | n/a | $0.00 | $0.00 | $0.00 |  |
| 30 | 20 | oracle | 0c | 24 | 1/17 | $25.55 | $0.00 | 2026-11-05 $+25.55 | 2.13c | 87.5% | $17.28 | $0.00 | $300.00 | eod_sell 8%, horizon 92% |
| 30 | 20 | pred_raw | 1c | 0 | 0/17 | $0.00 | $0.00 | none | n/a | n/a | $0.00 | $0.00 | $0.00 |  |
| 30 | 20 | pred_cal | 1c | 0 | 0/17 | $0.00 | $0.00 | none | n/a | n/a | $0.00 | $0.00 | $0.00 |  |
| 30 | 20 | oracle | 1c | 17 | 1/17 | $26.88 | $0.00 | 2026-11-05 $+26.88 | 3.36c | 100.0% | $11.12 | $0.00 | $301.00 | horizon 100% |
| 30 | 30 | pred_raw | 0c | 0 | 0/7 | $0.00 | $0.00 | none | n/a | n/a | $0.00 | $0.00 | $0.00 |  |
| 30 | 30 | pred_cal | 0c | 0 | 0/7 | $0.00 | $0.00 | none | n/a | n/a | $0.00 | $0.00 | $0.00 |  |
| 30 | 30 | oracle | 0c | 24 | 1/7 | $25.55 | $0.00 | 2026-11-05 $+25.55 | 2.13c | 87.5% | $17.28 | $0.00 | $300.00 | eod_sell 8%, horizon 92% |
| 30 | 30 | pred_raw | 1c | 0 | 0/7 | $0.00 | $0.00 | none | n/a | n/a | $0.00 | $0.00 | $0.00 |  |
| 30 | 30 | pred_cal | 1c | 0 | 0/7 | $0.00 | $0.00 | none | n/a | n/a | $0.00 | $0.00 | $0.00 |  |
| 30 | 30 | oracle | 1c | 17 | 1/7 | $26.88 | $0.00 | 2026-11-05 $+26.88 | 3.36c | 100.0% | $11.12 | $0.00 | $301.00 | horizon 100% |
| 60 | 10 | pred_raw | 0c | 35 | 2/27 | $-24.02 | $-24.02 | none | -2.29c | 0.0% | $13.00 | $24.02 | $154.05 | eod_sell 23%, horizon 77% |
| 60 | 10 | pred_cal | 0c | 0 | 0/27 | $0.00 | $0.00 | none | n/a | n/a | $0.00 | $0.00 | $0.00 |  |
| 60 | 10 | oracle | 0c | 32 | 2/27 | $25.97 | $-1.21 | 2026-11-05 $+27.19 | 1.62c | 65.6% | $22.53 | $1.21 | $316.00 | eod_sell 25%, horizon 75% |
| 60 | 10 | pred_raw | 1c | 16 | 1/27 | $-17.65 | $-17.65 | none | -2.21c | 0.0% | $9.65 | $17.65 | $85.50 | eod_sell 50%, horizon 50% |
| 60 | 10 | pred_cal | 1c | 0 | 0/27 | $0.00 | $0.00 | none | n/a | n/a | $0.00 | $0.00 | $0.00 |  |
| 60 | 10 | oracle | 1c | 16 | 1/27 | $27.86 | $0.00 | 2026-11-05 $+27.86 | 3.48c | 100.0% | $11.14 | $0.00 | $300.00 | horizon 100% |
| 60 | 20 | pred_raw | 0c | 17 | 2/17 | $-19.60 | $-19.60 | none | -2.31c | 0.0% | $11.10 | $19.60 | $312.00 | horizon 100% |
| 60 | 20 | pred_cal | 0c | 0 | 0/17 | $0.00 | $0.00 | none | n/a | n/a | $0.00 | $0.00 | $0.00 |  |
| 60 | 20 | oracle | 0c | 24 | 1/17 | $27.19 | $0.00 | 2026-11-05 $+27.19 | 2.27c | 87.5% | $17.31 | $0.00 | $300.00 | eod_sell 33%, horizon 67% |
| 60 | 20 | pred_raw | 1c | 0 | 0/17 | $0.00 | $0.00 | none | n/a | n/a | $0.00 | $0.00 | $0.00 |  |
| 60 | 20 | pred_cal | 1c | 0 | 0/17 | $0.00 | $0.00 | none | n/a | n/a | $0.00 | $0.00 | $0.00 |  |
| 60 | 20 | oracle | 1c | 16 | 1/17 | $27.86 | $0.00 | 2026-11-05 $+27.86 | 3.48c | 100.0% | $11.14 | $0.00 | $300.00 | horizon 100% |
| 60 | 30 | pred_raw | 0c | 15 | 1/7 | $-16.55 | $-16.55 | none | -2.21c | 0.0% | $9.04 | $16.54 | $85.50 | eod_sell 47%, horizon 53% |
| 60 | 30 | pred_cal | 0c | 0 | 0/7 | $0.00 | $0.00 | none | n/a | n/a | $0.00 | $0.00 | $0.00 |  |
| 60 | 30 | oracle | 0c | 24 | 1/7 | $27.19 | $0.00 | 2026-11-05 $+27.19 | 2.27c | 87.5% | $17.31 | $0.00 | $300.00 | eod_sell 33%, horizon 67% |
| 60 | 30 | pred_raw | 1c | 0 | 0/7 | $0.00 | $0.00 | none | n/a | n/a | $0.00 | $0.00 | $0.00 |  |
| 60 | 30 | pred_cal | 1c | 0 | 0/7 | $0.00 | $0.00 | none | n/a | n/a | $0.00 | $0.00 | $0.00 |  |
| 60 | 30 | oracle | 1c | 16 | 1/7 | $27.86 | $0.00 | 2026-11-05 $+27.86 | 3.48c | 100.0% | $11.14 | $0.00 | $300.00 | horizon 100% |

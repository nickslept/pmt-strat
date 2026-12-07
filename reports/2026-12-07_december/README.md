# December market: every model, March 16 to November 13, 2026

Market: "AI bubble burst in 2026?" (`config/december.yaml`, tick 0.1c). Polymarket books from pmdata only
(170 trading days; order-book days with no stock data were deleted). Stocks: Alpaca IEX midpoint each minute.
All results are walk-forward test days only, after fees, against $0 for doing nothing. Bankroll $1,000.

## Bottom line

No model makes money. Perfect foresight does, under every strategy, so the market has moves worth trading,
but the models cannot pick the minutes ahead of time: on the test days the taker model's AUC is 0.47 to 0.63
(0.5 is a coin flip), and its top-ranked minutes win no more often than average.

| Strategy | Model, best setting | Model, worst setting | Perfect foresight |
|---|---|---|---|
| Taker (Kelly, 1c target) | -$9 (10-day window, 16 trades) | -$320 (30-day window) | +$50 to +$67 |
| Maker (resting bid, 1c) | -$226 (20-day window) | -$276 (10-day, worst-case queue) | +$131 to +$157 |
| Combined, 1c target | -$235 | | +$194 (47% on $412 peak capital) |
| Combined, 0.5c target | -$241 | | +$112 |
| Combined, 0.25c target | -$247 | | +$65 |
| Taker threshold sweep (fixed 10 or 50 shares) | -$0.14 (threshold 0.6, 2 trades) | -$396 | n/a |
| Move model (15/30/60 min) | +$2.57 (1 trade) | -$1,540 | +$84 best (30 min, 1c margin) |

Perfect-foresight taker sweep on all 170 days (`oracle_sweep.md`): +$63 at a 0.5c target, +$76 at 1c
(annual Sharpe 3.2), +$96 at 2c, +$77 at 3c, with peak capital about $400.

## How much the price moves

- Yes trades between 6c and 36c (median about 15c); median spread 0.9c.
- Daily high-low range of the midpoint: median 0.6c. 60 of 170 days move at least 1c, 29 at least 2c, 7 at least 5c.
- Next 60 minutes: no move in 56% of minutes; 1c or more in 6%; 2c or more in 2.5%.
- Perfect-foresight profit comes from few days: the taker oracle trades on 9 of 158 test days, and the move
  oracle's best two days (Nov 5 and Nov 12, or Apr 15) carry most of its profit.

## Why the models lose

- Taker: none of the model's trades reached the target. Most were sold at the close or stopped out.
- Maker: about 40% of filled bids reach the 1c exit, but the average loss ($13 to $15, from stops and closing
  sales) is six times the average win ($2 to $2.50). The No side is adversely selected: the price moves against
  a filled No bid in the minutes after the fill.
- Move model: predicted and actual moves have almost no correlation (0.00 to 0.09), and it gets the direction
  right about 50% of the time. Trading on it pays the spread and fees with no edge.

## Files

- `taker/`: taker walk-forward, 10/20/30-day windows, fill-fraction and book-age checks.
- `maker/`: maker (resting order) backtest, both queue cancel rules, oracle by position size.
- `combined/`: taker vs maker vs combined at 0.25c, 0.5c and 1c targets, with peak capital.
- `thresholds/`: taker thresholds 0.05 to 0.6 at fixed size, targets 1 to 3c, ranking check.
- `move/`: midpoint-move regression, move sizes, fit statistics, backtests and the perfect-foresight bound.
- `oracle_sweep.md`: taker rules with perfect foresight, targets x stops, all 170 days.

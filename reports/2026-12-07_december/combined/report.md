# Taker, maker and combined, by profit target

Generated 2026-12-07 05:20 local. pmdata days 2026-03-16 to 2026-11-13; walk-forward 10-day window, 158 test days (2026-04-01 to 2026-11-13). Bankroll $1,000, stop 6c, Kelly fraction 0.25, max 400 shares per side, maker cancel rule: proportional.

- **Taker only**: buy at the ask when the taker model says so; sell into the bids once the bid clears entry + both taker fees + the target.
- **Maker only**: rest a bid at the best bid; once filled, rest a sell at entry + the target, rounded up to the 0.1c tick, no fee.
- **Combined**: each minute and side, take whichever is tradable with the larger Kelly fraction; a taker buy cancels the resting bid. Both kinds share the 6c stop and the closing exit.
- **Tick size**: 0.1c. With a 1c tick a resting sell cannot sit less than 1c above entry, so targets under 1c change only the taker side; with a finer tick the maker exit follows the target too (the maker entry labels stay the ones built at 1c).
- **Peak capital**: the most money tied up in open positions at any moment (entry price x shares). Return on peak = net P&L / peak capital. P&L per $ = net P&L / everything bought.

## Model

### Target 0.25c a share

| Strategy | Net P&L | Lots | Days traded | Hit rate | Stops | Peak capital | Return on peak | P&L per $ bought | Max drawdown | Fees |
|---|---|---|---|---|---|---|---|---|---|---|
| taker only | $-5.26 | 16 | 3 | 0.0% | 0 | $373.20 | -1.4% | -1.3% | $5.26 | $5.00 |
| maker only | $-244.97 | 33 | 16 | 48.5% | 4 | $388.00 | -63.1% | -4.7% | $246.30 | $27.64 |
| combined | $-247.44 | 49 | 18 | 32.7% | 4 | $399.88 | -61.9% | -4.4% | $248.77 | $30.40 |

### Target 0.5c a share

| Strategy | Net P&L | Lots | Days traded | Hit rate | Stops | Peak capital | Return on peak | P&L per $ bought | Max drawdown | Fees |
|---|---|---|---|---|---|---|---|---|---|---|
| taker only | $-4.09 | 15 | 2 | 0.0% | 0 | $373.20 | -1.1% | -1.0% | $4.09 | $4.22 |
| maker only | $-239.58 | 35 | 17 | 48.6% | 4 | $388.00 | -61.7% | -4.6% | $243.44 | $28.55 |
| combined | $-240.88 | 50 | 18 | 34.0% | 4 | $399.88 | -60.2% | -4.3% | $244.75 | $30.53 |

### Target 1c a share

| Strategy | Net P&L | Lots | Days traded | Hit rate | Stops | Peak capital | Return on peak | P&L per $ bought | Max drawdown | Fees |
|---|---|---|---|---|---|---|---|---|---|---|
| taker only | $-9.13 | 16 | 3 | 0.0% | 0 | $373.20 | -2.4% | -2.1% | $9.13 | $6.45 |
| maker only | $-233.53 | 33 | 18 | 36.4% | 4 | $388.00 | -60.2% | -5.0% | $246.31 | $28.91 |
| combined | $-234.84 | 48 | 19 | 25.0% | 4 | $399.88 | -58.7% | -4.6% | $247.62 | $30.89 |

## Perfect foresight

### Target 0.25c a share

| Strategy | Net P&L | Lots | Days traded | Hit rate | Stops | Peak capital | Return on peak | P&L per $ bought | Max drawdown | Fees |
|---|---|---|---|---|---|---|---|---|---|---|
| taker only | $33.83 | 246 | 14 | 100.0% | 0 | $403.03 | 8.4% | 1.0% | $16.34 | $83.05 |
| maker only | $53.90 | 69 | 34 | 98.6% | 0 | $414.40 | 13.0% | 0.7% | $0.00 | $0.01 |
| combined | $65.21 | 203 | 41 | 99.5% | 0 | $414.40 | 15.7% | 0.7% | $4.42 | $51.85 |

### Target 0.5c a share

| Strategy | Net P&L | Lots | Days traded | Hit rate | Stops | Peak capital | Return on peak | P&L per $ bought | Max drawdown | Fees |
|---|---|---|---|---|---|---|---|---|---|---|
| taker only | $44.51 | 230 | 13 | 99.6% | 0 | $403.03 | 11.0% | 1.5% | $16.25 | $79.50 |
| maker only | $89.84 | 69 | 34 | 98.6% | 0 | $414.40 | 21.7% | 1.2% | $0.00 | $0.01 |
| combined | $111.86 | 188 | 40 | 98.9% | 0 | $414.40 | 27.0% | 1.3% | $2.39 | $45.88 |

### Target 1c a share

| Strategy | Net P&L | Lots | Days traded | Hit rate | Stops | Peak capital | Return on peak | P&L per $ bought | Max drawdown | Fees |
|---|---|---|---|---|---|---|---|---|---|---|
| taker only | $67.38 | 124 | 9 | 100.0% | 0 | $403.03 | 16.7% | 3.3% | $2.36 | $57.46 |
| maker only | $157.13 | 61 | 34 | 96.7% | 0 | $411.60 | 38.2% | 2.2% | $0.00 | $2.34 |
| combined | $194.04 | 159 | 37 | 98.7% | 0 | $411.60 | 47.1% | 2.3% | $2.36 | $39.64 |

## Taker model quality on the test days

- 0.25c: yes AUC 0.615, base rate 3.0%; no AUC 0.515, base rate 1.0%
- 0.5c: yes AUC 0.630, base rate 2.8%; no AUC 0.515, base rate 1.0%
- 1c: yes AUC 0.466, base rate 2.3%; no AUC 0.480, base rate 0.6%

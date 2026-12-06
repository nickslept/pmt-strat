# Taker, maker and combined, by profit target

Generated 2026-12-06 14:05 local. pmdata days 2026-09-22 to 2026-11-13; walk-forward 10-day window, 27 test days (2026-10-08 to 2026-11-13). Bankroll $1,000, stop 6c, Kelly fraction 0.25, max 400 shares per side, maker cancel rule: proportional.

- **Taker only**: buy at the ask when the taker model says so; sell into the bids once the bid clears entry + both taker fees + the target.
- **Maker only**: rest a bid at the best bid; once filled, rest a sell 1 tick (1c) higher, no fee.
- **Combined**: each minute and side, take whichever is tradable with the larger Kelly fraction; a taker buy cancels the resting bid. Both kinds share the 6c stop and the closing exit.
- **Tick size**: every book price in this market is on a 1c grid, so a resting sell cannot sit less than 1c above entry. Targets under 1c change only the taker side (its exit needs fewer ticks after fees); the maker side is the same for every target here.
- **Peak capital**: the most money tied up in open positions at any moment (entry price x shares). Return on peak = net P&L / peak capital. P&L per $ = net P&L / everything bought.

## Model

### Target 0.25c a share

| Strategy | Net P&L | Lots | Days traded | Hit rate | Stops | Peak capital | Return on peak | P&L per $ bought | Max drawdown | Fees |
|---|---|---|---|---|---|---|---|---|---|---|
| taker only | $-9.58 | 1 | 1 | 0.0% | 0 | $312.00 | -3.1% | -3.1% | $9.58 | $5.58 |
| maker only | $-9.58 | 2 | 2 | 0.0% | 0 | $316.00 | -3.0% | -1.5% | $9.58 | $5.58 |
| combined | $-9.58 | 2 | 2 | 0.0% | 0 | $316.00 | -3.0% | -1.5% | $9.58 | $5.58 |

### Target 0.5c a share

| Strategy | Net P&L | Lots | Days traded | Hit rate | Stops | Peak capital | Return on peak | P&L per $ bought | Max drawdown | Fees |
|---|---|---|---|---|---|---|---|---|---|---|
| taker only | $-9.58 | 1 | 1 | 0.0% | 0 | $312.00 | -3.1% | -3.1% | $9.58 | $5.58 |
| maker only | $-9.58 | 2 | 2 | 0.0% | 0 | $316.00 | -3.0% | -1.5% | $9.58 | $5.58 |
| combined | $-9.58 | 2 | 2 | 0.0% | 0 | $316.00 | -3.0% | -1.5% | $9.58 | $5.58 |

### Target 1c a share

| Strategy | Net P&L | Lots | Days traded | Hit rate | Stops | Peak capital | Return on peak | P&L per $ bought | Max drawdown | Fees |
|---|---|---|---|---|---|---|---|---|---|---|
| taker only | $0.00 | 0 | 0 | n/a | 0 | $0.00 | n/a | n/a | $0.00 | $0.00 |
| maker only | $-9.58 | 2 | 2 | 0.0% | 0 | $316.00 | -3.0% | -1.5% | $9.58 | $5.58 |
| combined | $-9.58 | 2 | 2 | 0.0% | 0 | $316.00 | -3.0% | -1.5% | $9.58 | $5.58 |

## Perfect foresight

### Target 0.25c a share

| Strategy | Net P&L | Lots | Days traded | Hit rate | Stops | Peak capital | Return on peak | P&L per $ bought | Max drawdown | Fees |
|---|---|---|---|---|---|---|---|---|---|---|
| taker only | $-5.73 | 7 | 2 | 100.0% | 0 | $323.00 | -1.8% | -0.7% | $5.73 | $22.46 |
| maker only | $-10.02 | 16 | 5 | 62.5% | 2 | $404.00 | -2.5% | -0.8% | $12.70 | $5.80 |
| combined | $-15.79 | 22 | 6 | 72.7% | 2 | $416.00 | -3.8% | -0.8% | $18.47 | $23.23 |

### Target 0.5c a share

| Strategy | Net P&L | Lots | Days traded | Hit rate | Stops | Peak capital | Return on peak | P&L per $ bought | Max drawdown | Fees |
|---|---|---|---|---|---|---|---|---|---|---|
| taker only | $-5.74 | 6 | 2 | 100.0% | 0 | $323.00 | -1.8% | -0.7% | $5.74 | $21.67 |
| maker only | $-10.02 | 16 | 5 | 62.5% | 2 | $404.00 | -2.5% | -0.8% | $12.70 | $5.80 |
| combined | $-15.79 | 22 | 6 | 72.7% | 2 | $416.00 | -3.8% | -0.8% | $18.47 | $23.23 |

### Target 1c a share

| Strategy | Net P&L | Lots | Days traded | Hit rate | Stops | Peak capital | Return on peak | P&L per $ bought | Max drawdown | Fees |
|---|---|---|---|---|---|---|---|---|---|---|
| taker only | $13.80 | 5 | 1 | 100.0% | 0 | $323.00 | 4.3% | 2.9% | $0.00 | $15.51 |
| maker only | $-10.02 | 16 | 5 | 62.5% | 2 | $404.00 | -2.5% | -0.8% | $12.70 | $5.80 |
| combined | $-8.51 | 21 | 5 | 71.4% | 2 | $416.00 | -2.0% | -0.5% | $11.19 | $17.24 |

## Taker model quality on the test days

- 0.25c: yes AUC 0.462, base rate 1.7%; no AUC 0.641, base rate 3.3%
- 0.5c: yes AUC 0.462, base rate 1.5%; no AUC 0.641, base rate 3.3%
- 1c: yes AUC 0.462, base rate 1.5%; no AUC 0.462, base rate 1.9%

<!-- Exported from the design doc (Design tab), 2026-12-06. Tables are flattened: one cell per line. -->
# Polymarket AI-bubble strategy: feasibility and design
 · 
## Summary
The plan is buildable with free data, but the edge has to clear about 5¢ per share of round-trip cost (a 3¢ spread plus about 1¢ of taker fee each way), so it can only come from the big stock days, not from everyday drift.
Why the idea makes sense now: NVDA closed at $125.53 on Nov 20, 2026, about 47.5% below its $239.24 close on Oct 6. The "down 50%" line is $119.62, so one of the six resolution conditions is a few percent away. The Yes price jumped from about 21¢ to 67¢ that day. The market is now tightly tied to chip stocks.

What works: Alpaca's free IEX feed covers all 18 symbols (limit 30). Polymarket's order book websocket is public and needs no login. Matched Yes+No pairs can be merged into $1 for free through Polymarket's gasless relayer.

What is thin: The June 30, 2027 market has about $26K of liquidity and about $3.8K of volume in the last 24 hours. Only about 400 shares sit at the best ask. A model trained on a few months of recorded books will see only a handful of big-move days.

Company events: Two of the six conditions are company events (OpenAI or Anthropic bankruptcy, OpenAI acquired), which we will assume will be modeled only through stock prices. Anthropic listed on Nasdaq as ANT on Nov 19, 2026 at an $83 IPO price, so ANT joins the watchlist. OpenAI is still private, so its two events have no direct price signal until it lists.

End-of-day rule settled: at a fixed time before 4 PM ET, compare, for each matched Yes+No pair, selling both legs at the best bids against merging them into $1, and take the larger. Then, sell unmatched shares at the best bid. Merging happens only in this closing exit (details under Trading rules).

## Feasibility findings
Every data source the plan needs is free and reachable, and the market's own numbers were pulled live from Polymarket's public API on Dec 6, 2026.
### Data sources and limits
Item
Finding
Source
Alpaca free plan, stocks
30 websocket symbols, IEX feed only, history back to 2016, the latest 15 minutes of history blocked, 200 history calls per minute
Alpaca docs
Watchlist fit
18 symbols (NVDA, SOXX, TSM, ASML, AVGO, ANET, SMCI, ANT, MSFT, GOOGL, AMZN, META, ORCL, AMD, MU, SMH, QQQ, SPY), 12 slots spare. ANT trades on Nasdaq, so IEX should quote it; confirm with Alpaca's assets endpoint once an API key exists
Alpaca docs above
Polymarket order book stream
wss://ws-subscriptions-clob.polymarket.com/ws/market, public, events book, price_change, last_trade_price, tick_size_change, best_bid_ask; send PING every 10 seconds
Market channel docs
Polymarket price history
/prices-history returns trade-price history: daily points since Sep 23, 2026, hourly points since Nov 6, 2026; no past order books
Pulled from clob.polymarket.com
Taker fee
fee = shares × 0.04 × p × (1 − p) for Tech markets (this market's fee type is tech_fees). At 48¢ that is about 1.0¢ per share. Makers pay nothing
Fees docs
Merge Yes+No into $1
No fee listed. Gasless through the relayer for Deposit, Safe and Proxy wallets; a plain EOA wallet pays POL gas
Merge docs, Gasless docs
H100 rental price (dropped)
Considered and dropped, along with SiliconData. Polymarket's June 2027 H100 ladder has no strike below $1.40, well above the $1.00 trigger, and it resolves on a different index (Ornn's June average, not SiliconData's five-days-in-a-row test)
Polymarket H100 June 2027
### The market itself
Measure (June 30, 2027 market)
Value on Dec 6, 2026
Best bid / best ask (Yes)
45¢ / 48¢, a 3¢ spread
Shares at best ask, Yes
425 (about $204)
Shares at best ask, No
400 at 55¢ (about $220)
Yes ask-side value within 5¢ of the best ask
about $286
Tick size / minimum order
1¢ / 5 shares
Liquidity / 24h volume / total volume
$25.8K / $3.8K / $365K
Market opened
Sep 22, 2026
Yes and No books mirror each other exactly. A Yes ask of 48¢ for 425 shares is the same order as a No bid of 52¢ for 425 shares. So best bid Yes + best bid No = $1 − spread, here 45¢ + 52¢ = 97¢.

How often it moves: of about 680 hourly points since Nov 6, half show no change, about 9% move 2¢ or more, and the 99th-percentile hourly move is 8.5¢. The biggest hour moved 18¢. Daily, 21 of 64 days moved 2¢ or more.

Price path: 16¢ to 26¢ from late September to Nov 20, then 67¢ on Nov 21 after NVDA fell 14% on Nov 20, back to 28¢ on Nov 24, and 46¢ now. (NVDA move)

Round-trip cost: buying at the ask and selling at the bid costs the 3¢ spread plus about 2¢ of fees. To break even, the price must move about 5¢: the bid has to climb about 2¢ above the ask you paid.

## System design
The system is a one-way pipeline: record raw data, store it untouched, then build features, labels, models and backtests from the stored files, so any step can be rerun without re-recording.
### Data recorder
One process, two websockets. Alpaca IEX for quotes and trades on the 18 symbols; Polymarket's market channel for both the Yes and No tokens of the June 30, 2027 market (and optionally the Dec 31, 2026 market, which tracks the same conditions).

Stamp everything on arrival with your own clock in UTC, next to the exchange's timestamp. The gap between the two shows feed delay.

Keep full books, not just the top. Store each book snapshot and every price_change, so the backtester can rebuild the book at any moment and see how many shares sat at each price.

Reconnect and resnapshot. On any disconnect, reconnect and wait for a fresh book message before trusting the book again. Log the gap so the backtester can skip it.

Record all day, trade only in market hours. Polymarket trades 24/7. Overnight data still matters because the opening move often reflects it.

Daily backfill. After the close, pull Alpaca's 1-minute bars and IEX history for the day as a check against what the stream recorded.

### Storage
Raw messages go to one file per source per day (JSON lines while recording, converted to Parquet after the close). Raw files are never edited.

A small database or CSV keeps fixed reference values: each stock's all-time-high close and its threshold price (NVDA $119.62 = 50% of $239.24, SOXX at 60% of its high, the five suppliers at 50%).

Size is small: a few hundred MB per month at most, so a laptop disk is enough.

### Feature pipeline
Features are computed on a fixed 5-second grid during market hours, using only data already received at each moment (no peeking ahead).
Feature group
Examples
Stock moves
Log returns of each symbol over 5 s, 1 min, 5 min, 30 min, since the open, and since yesterday's close, using the IEX quote midpoint price
Basket
Equal-weight return of the 7 named stocks; return of SOXX minus QQQ (chips versus tech)
Distance to the rules
How far each stock sits from its threshold, in percent and in recent volatilities; how many of the four stock conditions are within 5%; ANT's drop from its high since listing
Volatility
Realized volatility of NVDA and SOXX over 5 and 30 minutes
Polymarket book
Spread, shares at best bid and ask, imbalance (bid size versus ask size), seconds since the book last changed, the Yes price itself
Time
Minutes since the open, minutes to the close, day of week
Log returns are used because they add up over time (a 1-minute return is the sum of its 5-second parts) and treat rises and falls symmetrically, which keeps features comparable across stocks and days.
## Labeling and model
Each 5-second snapshot gets a yes/no answer to one question: if I bought right now at the ask, would I have been able to sell at my target before hitting my stop or the end-of-day exit?
### Triple-barrier labels
For a buy-Yes trade at snapshot time t:
Entry price = the Yes best ask at t. Entry fee = 0.04 × p × (1 − p) per share at that price.

Target = the price the Yes best bid must reach so that selling there clears entry price + entry fee + exit fee + your profit per share. Profit per share is a setting (for example 3¢).

Stop = entry price minus a stop distance (a setting, for example 6¢), checked against the best bid, since that is where you would sell.

Cutoff = the fixed end-of-day exit time.

Walk forward through the recorded bids after t. Label 1 if the bid reaches the target first. Label 0 if it hits the stop first or reaches the cutoff without either.

The buy-No labels are built the same way from the No book. The labels use the bid, not the ask, because a taker sells into the bid; an ask reaching your target only means someone else wants to sell there.
### Model
Two XGBoost classifiers: one says "buying Yes now hits target", the other "buying No now hits target". XGBoost builds many small decision trees, each one fixing the errors of the ones before. It handles mixed features well and needs no scaling.

Sample output at 10:42:15 ET: P(Yes hits target) = 0.62, P(No hits target) = 0.18, with Yes ask 48¢ and 425 shares there. The trading rules turn that into "buy Yes now, this many shares". It is a decision about the current moment only; a new prediction comes every 5 seconds.

Calibration: XGBoost's raw scores are often over- or under-confident. Calibration (isotonic or Platt scaling, fit on a held-out slice) maps them so that, across all the times the model said 0.62, the target was hit about 62% of the time. Kelly sizing depends on that number being honest.

Overlapping labels: neighboring snapshots share most of their future, so their labels are nearly copies. Leave a gap (a "purge") of at least the longest holding time between each training slice and its test slice so the test is not leaked.

### Training window and walk-forward
Window setting: train_window_days (for example 10, 20, 40) with mode = rolling | expanding. Rolling forgets old days; expanding keeps all history.

Walk-forward: train on days 1 to N, calibrate on the next 2 days, test on the day after, then slide forward one day and repeat. Every test day is one the model never saw.

Window sweep: run the whole walk-forward for each window size and compare the metrics below. The best window is the one whose results stay good across folds, not the one with the single best fold.

## Trading rules and backtester
Every buy is its own lot with its own target and stop, positions are sized by fractional Kelly and capped by the shares at the best ask, and everything is flat by a fixed time before the 4 PM ET close.
### Entry
Trade only from 9:30 AM to 3:30 PM ET; no new entries in the last 30 minutes.

Enter when the calibrated probability clears a threshold (a setting) and the expected profit after fees is positive.

Buy only at the best ask, as a taker, and never more than the shares shown there.

Minimum order is 5 shares; skip smaller signals.

### Sizing: fractional Kelly with caps
For one lot, let p = calibrated probability of hitting target, W = profit per share if it does, L = loss per share if the stop is hit (both after fees). Then:

f* is the full-Kelly share of bankroll to put at risk; k is the Kelly fraction, for example 0.25. If f* is zero or negative, do not trade. Shares to buy = the smallest of: Kelly shares, best-ask shares × fill_fraction, and the room left under max_position_per_side.
### Per-lot tracking
Each fill creates a lot: side (Yes or No), shares, entry price, entry fee, entry time, target, stop. Tracking is easy: a list of lots, each checked against the current bid every snapshot. Take-profit sells that lot at the bid once the bid reaches its target; stop-loss sells it once the bid falls to its stop. There is no time stop.
### End-of-day exit (fixed time, for example 3:50 PM ET)
Merging happens only here, never during the day. At the exit time the system compares selling against merging for every matched pair and takes whichever returns more.
Pair up lots. Polymarket has no lots: a merge takes an amount, burns that many Yes and No shares from your balance and pays $1 each. The number of pairs is the smaller of your Yes and No balances; the rest is the remainder. Matching lots oldest first is only this system's bookkeeping for per-lot P&L, and it does not change the total.

Pick the better exit. For each pair, sell both sides at the bids only if Yes bid + No bid − exit fees is more than $1.00. Otherwise merge. Since the pair cost the same either way, this always gives the higher profit, or the smaller loss. A tie goes to merge.

Value both options for the pairs.
Sell value per pair = Yes bid + No bid − Yes exit fee − No exit fee, walking down each bid book when the pairs outnumber the shares at the best bid.

Merge value per pair = $1.00, with no fee.


Record profit and loss per lot. For a merged pair: $1.00 − Yes entry price − No entry price − both entry fees, split across the two lots. For a sold lot: its bid − its entry price − its fees.

Sell the remainder at the best bid, walking down levels if needed.

Situation at exit time
What the system does
Both books live
Compare as above
A book is stale (no update for a set number of seconds, or a websocket gap)
Fetch a fresh snapshot over REST. If it is still stale, merge, since $1.00 does not depend on the book, and log it
A side has no bid (for the pairs or the remainder)
Decision (Dec 6, 2026): assumed never to happen. There is always at least one bid on each side's book, so unmatched shares are always sold at the best bid and the backtest does not model this case.
Yes bid + No bid − exit fees above $1.00
Sell both legs; the comparison picks this on its own
Worked example. A Yes lot was bought at 40¢ and a No lot at 50¢, so the pair cost 90¢ plus about 2¢ of entry fees. At the exit, the Yes bid is 45¢ and the No bid is 52¢, so both lots are in profit on their own.
Option
Pair receives
Pair profit
Sell both at the bids
45¢ + 52¢ − about 2¢ of fees = 95¢
+3¢
Merge
$1.00
+8¢
The two bids add up to $1 minus the 3¢ spread, so selling usually returns less than merging even when each lot is up. Selling wins only if the bids add up to more than $1 plus the exit fees, which needs the Yes and No books to stop mirroring each other. The comparison stays in the code so the system catches that case if it ever happens.
### Backtester
Replay recorded books event by event, rebuilding the full Yes and No books at each moment.

Fills: buys take shares at the best ask up to fill_fraction of the shown size (default 1.0, which you chose). Sells walk the bid book. Your own fills remove those shares from the replayed book for the rest of that moment.

Latency: a setting (for example 500 ms) between the signal and the book used for the fill, so the backtest does not trade on a book it could not have reached.

Fees: charged per fill with the Tech formula. Merges cost nothing.

Outputs: a trade log (one row per lot, with entry, exit, reason, fees, P&L) and a daily equity curve.

## Metrics
Judge the strategy on walk-forward test days only, after fees, and against a do-nothing baseline of zero.
Metric
What it tells you
Net P&L and P&L per share
Whether it makes money after the spread and fees
Max drawdown
The worst peak-to-trough fall of the equity curve, in dollars and percent
Sharpe ratio
Average daily return divided by its day-to-day swing; above 1 is decent, but noisy with few days
Sortino ratio
Like Sharpe but counts only down days as risk
Calmar ratio
Return divided by max drawdown
Hit rate
Share of lots that reach take-profit
Average win versus average loss
Together with hit rate, shows whether wins pay for losses
Profit factor
Gross profit divided by gross loss; above 1.0 makes money
Expectancy per trade
Average P&L per lot, the number that must beat costs
Exposure and turnover
Time in the market and shares traded per day
Exit mix
Share of lots closed by take-profit, stop and end-of-day exit
Calibration (Brier score, reliability plot)
Whether a 0.6 prediction wins about 60% of the time
Precision at the trading threshold
Of the moments the model said "buy", how many hit target
P&L by window size and by fold
Whether results hold across training windows and days, or depend on one lucky day
P&L with fill_fraction 0.25 and 0.5
How much of the result depends on the 100% fill assumption
## Risks
Nothing found makes the plan unworkable, but four risks decide whether a backtest edge is real: costs, thin data, optimistic fills and moves the model cannot see.
Risk
Why it matters
Mitigation
Costs versus typical moves
About 5¢ round trip; only about 9% of hours move 2¢ or more
Require expected profit after fees; expect few trades, mostly on big stock days
Little training data
Recorded books start now; big-move days may be a handful per month
Record for at least 2 to 3 months before trusting results; keep the model small (shallow trees, few features)
100% of best-ask fills is optimistic
Other traders see the same stock move and race for the same 400 shares; a backtest cannot know who got there first
Report results at fill_fraction 0.25 and 0.5 too, and add latency
Fills move the book
425 shares at the best ask is about $200; larger orders are cut to that size
The best-ask cap already limits this; track how often the cap binds
Company events
Anthropic listed on Nasdaq as ANT on Nov 19, 2026, so bankruptcy risk there now shows in a price. OpenAI is still private, so an OpenAI bankruptcy or acquisition has no direct signal, only indirect moves in partners like MSFT
ANT is on the watchlist. Add OpenAI's ticker once it lists (12 of 30 Alpaca slots are free); until then the stop-loss and daily exit cap the damage
Regime change
The market behaves differently when NVDA is 5% from its threshold than when it is 30% away
Use distance-to-threshold features; prefer a rolling window; compare windows
Overnight and off-hours moves
Polymarket trades 24/7, earnings land after the close (NVDA reported on Nov 17)
Being flat overnight avoids the risk; opening gaps reduce the edge at 9:30
Resolution jump
If three conditions are met, the market resolves at once and prices jump to 0 or $1
Stops cannot protect against a jump; keep position caps small
Rule details
"All-time high" means the highest close; NVDA's is taken as $239.24 from Oct 6, 2026
Confirm each stock's all-time-high close from full history before building features
Access
Polymarket's availability depends on where you live
Confirm eligibility before any live trading
## Sources
Alpaca market data plans

Polymarket fees

Polymarket merge and gasless transactions

Polymarket market websocket channel

Polymarket market page; book, price history, tick size and minimum order pulled from Polymarket's public API on Dec 6, 2026

Anthropic IPO (Yahoo Finance) and first trading day (StockTitan)

NVDA on Nov 20, 2026 (Trefis) and NVDA peak and drawdown (FourWeekMBA)


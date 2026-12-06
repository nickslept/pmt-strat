<!-- Exported from the design doc (Build plan tab), 2026-12-06. Tables are flattened: one cell per line. -->
# Build plan
This tab turns the design into work a lead agent (Opus 5.5) can split across subagents. The Design tab is the source of truth for every trading and modeling decision; this tab says how to build it.
## Deadline plan: due Tuesday night, Dec 8
The build switches to a backtest on historical data: Polymarket order books from Predexon and Alpaca's historical IEX quotes, whose midpoint is the same price the live system will see. The live recorder runs Monday to check that Predexon's books match live ones, and it becomes the data source from then on. Where this section and the sections below disagree, this section wins.

**Order book source (decided Dec 6):** pmdata.dev replaces Predexon for order book history; the June 30, 2027 market stays the only market. pmdata records every book change (Yes book; No is its mirror, checked against 249 Predexon snapshots). Each UTC day is released 21 days later, so Predexon fills the latest three weeks. Load with `scripts/load_pmdata.py`; per-day sources in `data/reports/book_sources.csv`.

**Maker orders (decided Dec 6, queue-based):** the backtest can also rest limit orders (`backtest/queue.py`, `backtest/maker_engine.py`, labels in `labels/maker.py`, run with `scripts/run_maker.py`). An order joins the back of the queue at its price; trades at that price use up the queue ahead first; partial fills are allowed; repricing goes to the back of the new queue. Cancels ahead of us are run two ways: "proportional" (spread evenly through the queue) and "none" (worst case). Data API trade times can trail the book by a few seconds, so a book drop already credited is not counted again when its trade prints within 5 s. Maker fee 0 per Polymarket's fee page; no rebate counted. Only pmdata days (every book change) are used.

**Monday check of the fill model:** after `scripts/compact.py --date 2026-12-07`, run `scripts/check_queue_live.py --date 2026-12-07`. No orders are placed, so it checks the model's inputs: whether trades show up as level drops in the live book and with what lag, the share of best-level volume that leaves by cancels rather than trades, and maker probe fill rates on the live book with ms trades vs Data API trades. When pmdata releases Dec 7 (about Dec 28), rerun with `--pmdata` to compare probes on pmdata's book for the same day.

### Historical data available
Data
Source
Coverage for this market
Cost
Polymarket order books, full L2 snapshots
Predexon (key PREDEXON_API_KEY)
Sep 22, 2026 to now: a full book snapshot within 60 seconds of every trade, all 1,701 trades covered. Books are captured only when a trade happens, not when quotes move
Free
Every Polymarket trade (price, size, side, outcome, time to the second)
Polymarket Data API v2, /v2/trades?condition_id=...
All 1,701 trades since Sep 22, 2026
Free
Stock quotes, IEX, top of book (the midpoint the strategy uses)
Alpaca historical quotes with feed=iex
Back to 2016; ANT only since Nov 19, 2026
Free, 200 calls a minute
Stock quotes, all exchanges (SIP), optional cross-check
Alpaca historical quotes with feed=sip, free if the request ends at least 15 minutes ago (FAQ)
Back to 2016
Free
Full-depth stock order books
Not offered by Alpaca
Not needed; the strategy only uses the midpoint
n/a
Polymarket's own minute price history is not used: it is trade prices only and too limited.
The backtest uses the IEX midpoint because that is what the live system will see. A SIP comparison for NVDA and SOXX on a few days shows how far the IEX midpoint drifts from the national one; it is optional and runs only if time allows.
The main risk: the book is seen only when someone trades. This market averages about 23 trades a day, roughly 12 to 20 of them in market hours, and some days have one or two. Between trades the backtest has to assume the book did not change, sometimes for hours. That means it may buy at an ask that had already moved, and it may miss take-profit or stop moments that happened between trades. The backtest marks each decision with the age of the book it used, and the report shows results with and without decisions made on books older than 15 minutes. Monday's live recording shows how much the book really moves between trades.
### If Predexon falls short
The fallback estimates the book from trades, and it is weak. A buyer filling at a price shows roughly where the ask was, and a seller shows the bid. But with about 23 trades a day, the estimate is often hours old. The trade side is the side of that wallet, which may have been the maker rather than the taker, and sizes at each price are unknown. A backtest on that would test the code, not the edge. A paid backup with books on every quote change is pmdata.dev, at $49 a month.
### What changes for Tuesday
Area
Full plan
Tuesday version
Polymarket data
24/7 recorder for months
Predexon books Sep 22 to Dec 7 for training and backtest; live recorder Monday as a check, then the ongoing source
Stock data
Live IEX quotes, 24/7
Historical IEX quotes for all 18 symbols, midpoint sampled each minute; SIP cross-check only if time allows
Decision grid
5 seconds
1 minute, using the latest Predexon book at or before each minute
Recorder host
Cloud VM
Your computer, awake during Monday market hours (Tuesday too if possible)
History length
2 to 3 months recorded
About 52 trading days, Sep 22 to Dec 4
Window sweep
Many sizes
10, 20 and 30 trading days, rolling only
Reports
Full report
One Markdown report with the core metrics, an equity curve, fill-fraction results at 1.0, 0.5 and 0.25, and results split by book age
Cut
24/7 VM, live trading, anything not needed for the report
With about 52 trading days and a 20-day window, walk-forward produces about 30 test days, and only a handful of those had big moves (Nov 5, 6, 20 and 21 stand out). Treat Tuesday's result as a first read, not proof.
### Timeline (Eastern time)
When
Agents
Nick
Sun Dec 6
W0 scaffold; loaders for Predexon books, Polymarket trades and Alpaca IEX quotes; book replay; live recorder ready
Repo attached, keys set
Mon Dec 7
Features, labels, backtester in parallel; recorder runs 9:30 AM to 4 PM
Computer awake during market hours
Tue Dec 8, by 3 PM
Model training, walk-forward, report; compare Monday's recording with Predexon's books for the same trades
Review the report
Tue Dec 8, night
Final report and doc updates
Submit
## Workstreams and order
The recorders ship first because every day they are not running is a day of order-book history lost; everything else can be built against small test files while data piles up.
W0, first, alone. Repo scaffold, shared config, data schemas, test fixtures. Every other workstream imports these.

W1 and W2 in parallel, as soon as W0 lands. Get both recorders running around the clock within the first few days.

W3 next. Converts raw files to Parquet and rebuilds the order book at any moment. W4, W5 and W7 all read through it.

W4, W5 and W7 in parallel. Features, labels and the backtest engine are independent once W3 exists. W7 can be built and tested with a dummy signal before any model exists.

W6, then W8. Training needs features and labels; reports need backtest output.

W9 later. Live trading starts only after walk-forward backtests show an edge, and only after Nick approves it.

The interfaces between workstreams are files and function signatures fixed in the shared spec below, so subagents never need to read each other's code.
## Shared spec (every subagent follows this)
### Stack
Python 3.12, managed with uv; one pyproject.toml.

Streams: alpaca-py for the Alpaca IEX stream and daily backfill; websockets for Polymarket's market channel.

Data: pyarrow and polars for Parquet; pandas only where a library needs it.

Model: xgboost, scikit-learn (isotonic calibration, Brier score).

Config and checks: pydantic settings loaded from YAML; pytest; ruff for lint and format.

Reports: matplotlib charts plus a Markdown or HTML summary per run.

py-clob-client only in W9, later.

### Repo layout

### Data schemas
All timestamps are UTC nanoseconds (int64). Every stored row keeps ts_recv (our clock) and ts_exch (the exchange's clock, when sent).
Table
Columns
raw/*.jsonl
ts_recv, source, channel, payload (the message as received)
alpaca_quotes
ts_exch, ts_recv, symbol, bid_px, bid_sz, ask_px, ask_sz
alpaca_trades
ts_exch, ts_recv, symbol, px, sz, conditions
pm_book_events
ts_exch, ts_recv, asset_id, outcome (yes or no), event (snapshot, change), side (bid or ask), price, size
pm_trades
ts_exch, ts_recv, asset_id, outcome, price, size, taker_side
gaps
source, start_ts, end_ts, reason
features
ts (5-second grid), one column per feature, is_valid
labels
ts, outcome, entry_px, entry_sz, target_px, stop_px, label (1 or 0), exit_ts, exit_reason
predictions
ts, outcome, p_raw, p_cal, model_id, fold_id
trade_log
lot_id, outcome, entry_ts, entry_px, shares, entry_fee, exit_ts, exit_px, exit_fee, exit_reason (take_profit, stop, eod_merge, eod_sell), pnl
equity_daily
date, pnl, equity, exposure, n_trades
### Config settings (defaults in config/default.yaml)
Setting
Default
Meaning
snapshot_interval_s
5
Feature and decision grid
profit_per_share
0.03
Profit target per share after fees, in dollars
stop_distance
0.06
Stop below the entry ask, in dollars
entry_threshold
0.60
Calibrated probability needed to buy
kelly_fraction
0.25
Share of full Kelly
max_position_per_side
400
Shares, Yes and No each
fill_fraction
1.0
Share of the best-ask size the backtest assumes it gets
latency_ms
500
Delay between signal and the book used for the fill
fee_rate
0.04
Tech taker rate in fee = shares × rate × p × (1 − p)
min_order_shares
5
Polymarket minimum
session_start / last_entry / exit_time
09:30 / 15:30 / 15:50 ET
Trading hours, no-entry cutoff, closing exit
train_window_days / window_mode
20 / rolling
Training window size and rolling or expanding
calib_days / test_days
2 / 1
Walk-forward slices after each training window
stale_book_s
30
Seconds without an update before a book is untrusted
symbols
the 18 tickers
Alpaca watchlist
market_tokens
Yes and No token ids
June 30, 2027 market
thresholds
NVDA 50%, SOXX 40%, TSM/ASML/AVGO/ANET/SMCI 50%
Drop from all-time-high close that counts
Labels never run past exit_time, so splitting train, calibration and test by whole trading days already keeps them from overlapping.
### Conventions
No peeking. A feature at time t may use only rows with ts_recv at or before t. W4 includes a test that shifts future data and checks nothing changes.

UTC inside, Eastern time only at the edges (config and reports). Use zoneinfo, never fixed offsets.

Secrets from environment variables (ALPACA_API_KEY, ALPACA_SECRET_KEY, PREDEXON_API_KEY); .env is git-ignored and never committed.

Tests run offline against tests/fixtures/; no network in pytest.

Settings come from config, never hard-coded; every run saves the config it used next to its outputs.

One branch and pull request per workstream, with a short README section on how to run it.

## Workstream cards
Each card is a self-contained brief for one subagent: what to build, what it reads, what it must hand over, and the tests that prove it is done.
### W0 Scaffold and spec
Goal: the repo skeleton every other workstream builds in.

Outputs: the layout above; config.py (pydantic settings from default.yaml), schemas.py (Arrow schemas for every table), timeutil.py (UTC and ET helpers, trading calendar), fees.py (the fee formula); small synthetic fixtures (one fake trading day of quotes and books); CI running ruff and pytest.

Accept when: uv run pytest passes on a clean clone; the config loads and rejects an unknown key; fees.py returns about $0.00998 for 1 share at 48¢.

### W1 Alpaca recorder
Goal: record IEX quotes and trades for the 18 symbols around the clock, plus a daily backfill.

Inputs: ALPACA_API_KEY, ALPACA_SECRET_KEY, symbols from config.

Outputs: hourly raw/alpaca/YYYY-MM-DD/HH.jsonl files; gaps rows on disconnect; a nightly job that pulls the day's 1-minute bars for checking.

Accept when: it runs 24 hours without crashing; it reconnects after a forced disconnect and logs the gap; a replay test parses fixture messages into the alpaca_quotes and alpaca_trades schemas.

Decisions that apply: IEX quote midpoint is the price; record trades too so the proxy can be checked; free plan, 30-symbol cap.

### W2 Polymarket recorder
Goal: record the full Yes and No order books of the June 30, 2027 market around the clock.

Inputs: market_tokens from config; no credentials needed.

Outputs: hourly raw/polymarket/...jsonl; gaps rows; a REST /book snapshot every 5 minutes as a cross-check.

Accept when: it sends PING every 10 seconds; after a reconnect it waits for a fresh book message before trusting levels; the book rebuilt from stream events matches the REST snapshot on a live check.

Decisions that apply: taker only; real recorded snapshots drive the backtest; record all hours even though trading is 9:30 to 3:50 ET.

### W3 Storage and replay
Goal: turn raw files into Parquet and answer "what did the book look like at time t?"

Outputs: compact.py (nightly JSONL to Parquet per table per day); book.py with BookReplay.at(ts) -> Book (levels for bids and asks, is_stale); load.py helpers that return tables for a date range.

Accept when: compaction is repeatable (running it twice gives the same files); a fixture book rebuilt at 10 sample times matches hand-checked values; stale flags appear inside every logged gap.

### W4 Features
Goal: one row of features every 5 seconds during the session.

Inputs: W3 tables, config thresholds and all-time-high closes.

Outputs: features/YYYY-MM-DD.parquet with the groups listed on the Design tab (stock log returns, basket, distance to thresholds including ANT's drop from its high since listing, volatility, book state, time of day).

Accept when: the no-peeking test passes; no NaNs on valid rows; values on the fixture day match a hand calculation for three timestamps.

### W5 Labels
Goal: a 1 or 0 for buying Yes and for buying No at every snapshot.

Inputs: W3 book replay, config profit_per_share, stop_distance, exit_time, fee_rate.

Outputs: labels/YYYY-MM-DD.parquet per the schema.

Accept when: hand-built cases pass (bid hits target first, stop first, neither before the exit time); target includes both fees; labels use the bid for exits and the ask for entry.

### W6 Model training
Goal: two calibrated XGBoost classifiers, trained walk-forward.

Inputs: W4 features, W5 labels, train_window_days, window_mode, calib_days, test_days.

Outputs: predictions for every test day, saved models, and a fold table (dates, sizes, Brier score, AUC).

Accept when: no test day is ever inside its own training or calibration slice; a window sweep (for example 10, 20, 40 days) runs from one command; calibration plots are saved.

### W7 Backtester
Goal: replay recorded books with the trading rules and produce a trade log.

Inputs: W3 replay, predictions (or a dummy signal for testing), all trading settings.

Outputs: trade_log and equity_daily per run.

Accept when: a hand-checked day reproduces exactly; buys never exceed the best-ask size × fill_fraction; nothing opens after last_entry; everything is flat after exit_time; the closing exit merges pairs unless both bids minus fees beat $1.00; unmatched shares sell at the best bid.

Decisions that apply: per-lot take-profit and stop, no time stop; fractional Kelly with per-side cap; merging only in the closing exit; a bid is always assumed to exist.

### W8 Metrics and reports
Goal: one report per run that answers "is there an edge?"

Outputs: every metric on the Design tab's Metrics table, an equity curve, drawdown chart, calibration plot, and results at fill_fraction 1.0, 0.5 and 0.25.

Accept when: metrics on a fixture trade log match hand-computed values; the report states the config and date range used.

### W9 Live trading (later, not part of this build)
Starts only after Nick reviews W8 results and approves. Needs Polymarket wallet credentials then, uses the same features, model and exit rules, and adds kill switches and position limits.

## What Nick must provide
Everything below is dated for the Tuesday deadline; the agents are blocked until the first three items exist.
By Sunday noon: a private GitHub repository, added to this project in Project settings, under resources.

By Sunday noon: three keys, set as environment variables in the Claude Code cloud environment the build runs in (environment settings, environment variables): ALPACA_API_KEY, ALPACA_SECRET_KEY, PREDEXON_API_KEY. On your own computer, put the same three in a .env file in the repo folder; .env is git-ignored. Never paste keys in chat or commit them.

By Sunday evening: Python 3.12 on your computer, for the Monday and Tuesday recorder.

Monday and Tuesday, 9:30 AM to 4 PM: keep that computer awake with the recorder running.

A budget cap for agent usage through Tuesday.

Not needed now: a cloud VM, Polymarket wallet or trading credentials.

## Kickoff prompt for the lead agent
Paste this into a new Opus 5.5 session that has the repository attached, once docs/design.md and docs/build-plan.md are committed.


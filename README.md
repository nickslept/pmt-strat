# pmedge: Do chip-stock moves give a tradable intraday edge on Polymarket's "AI bubble" markets?

A research backtest of short-horizon trading strategies on two Polymarket prediction markets whose
resolution depends on drawdowns in AI and semiconductor stocks. The repository contains the full
pipeline (data ingestion, a live order-book recorder, feature and label construction, walk-forward
models, an execution simulator with a maker queue model, and report generation) together with every
report produced so far.

**Status:** research only. No live trading code exists and none is planned in this repository.
**Conclusion to date:** no model tested makes money after costs on either market (Section 8).

---

## Contents

- [Abstract](#abstract)
- [1. Research question and markets](#1-research-question-and-markets)
- [1b. System architecture](#1b-system-architecture)
- [2. Data](#2-data)
- [3. Features and labels](#3-features-and-labels)
- [4. Classification models: taker and maker](#4-classification-models-taker-and-maker)
- [5. Move regression model and combined chooser](#5-move-regression-model-and-combined-chooser)
- [6. Execution simulation and backtest engines](#6-execution-simulation-and-backtest-engines)
- [7. Evaluation methodology](#7-evaluation-methodology)
- [8. Results](#8-results)
- [9. Discussion, limitations and threats to validity](#9-discussion-limitations-and-threats-to-validity)
- [10. Reproducing the results](#10-reproducing-the-results)
- [Appendix: report index](#appendix-report-index)

---

## Abstract

This project tests whether 1-minute moves in AI and semiconductor stocks, combined with the live
Polymarket order book, can predict short-horizon price changes in two Polymarket "AI bubble burst"
markets well enough to trade at a profit after the spread and Polymarket's taker fee. The data are
full-depth order-book histories from pmdata.dev (June 2027 market: 39 trading days, 2026-09-22 to
2026-11-13; December 2026 market: 170 trading days, 2026-03-16 to 2026-11-13) and Alpaca IEX
1-minute midpoints for 18 equities and ETFs. Four model families were evaluated: a taker classifier
(Section 4), a maker classifier with queue-based fills (Section 4), a combined taker/maker chooser
and a midpoint-move regression (Section 5). All were evaluated on rolling walk-forward test days with
10-, 20- and 30-day training windows, after fees, against a do-nothing baseline of $0 and against
perfect-foresight ceilings computed under the same trading rules. No model configuration earns a
meaningful profit on either market. On the June market every model either never trades or loses
between $2.75 and $101.62. Even the perfect-foresight ceilings are only +$13.80 to +$53.49, almost
all of it from 2026-11-05. On the December market the taker model loses $9.13 to $319.68, the
maker model $226.12 to $275.50 and the combined chooser $234.84 to $247.44. The only positive model
result is +$2.57 from a single move-model trade. Perfect foresight earns up to +$194.04 (combined
chooser, 1¢ target, $411.60 peak capital), so tradable variance exists in hindsight. The failure is
one of prediction: pooled out-of-sample AUC for the 1¢ taker labels is 0.463 to 0.490 on the December market and 0.346 to 0.462 on the June market. On the December
market, every minute the model scored at or above the 0.6 entry threshold lost (0.0% precision), and the correlation between
predicted and realised midpoint moves is at most 0.087.

---

## 1. Research question and markets

### 1.1 Question

Polymarket lists binary markets that pay $1 per Yes share if an "AI bubble" event occurs before a
deadline. Most of the resolution conditions are price conditions on listed equities: a stock closes
a fixed fraction below its all-time-high close. The Yes price should therefore respond to intraday
moves in those stocks, and the Polymarket order book is thin and slow relative to the equity
market. The question this project tests is:

> Can a model that observes 1-minute equity prices and the Polymarket order book predict
> short-horizon (minutes to the same trading day) moves in the Yes price well enough to profit
> after the bid-ask spread and Polymarket's taker fee?

The null hypothesis is that it cannot: the Polymarket price already reflects the equity
information available at decision time, or the residual moves are too small to clear costs.
The do-nothing baseline earns $0.

### 1.2 Markets

| | June market | December market |
|---|---|---|
| Question | "AI bubble burst by June 30, 2027?" | "AI bubble burst in 2026?" |
| Config | `config/default.yaml` | `config/december.yaml` |
| pmdata slug | `ai-bubble-burst-by-june-30-2027` | `ai-industry-downturn-by-december-31-2026-857` |
| Market opened | 2026-09-22 | 2025-11-20 |
| Tick size | 1¢ (`0.01`) | 0.1¢ (`0.001`) |
| History studied | 2026-09-22 to 2026-11-13 order-book days (pmdata releases each day 21 days late) | 2026-03-16 to 2026-11-13 (170 trading days) |
| Data folder | `data/` | `data_dec/` |

Condition and token identifiers, row counts and the per-symbol roles are in Section 2.2 and 2.3.

Both configs share the same 18-symbol equity universe (NVDA, SOXX, TSM, ASML, AVGO, ANET, SMCI,
ANT, MSFT, GOOGL, AMZN, META, ORCL, AMD, MU, SMH, QQQ, SPY) and the same resolution thresholds,
expressed as a drop from the all-time-high close:

| Named instrument | Threshold drop from ATH close |
|---|---|
| NVDA, TSM, ASML, AVGO, ANET, SMCI | 50% |
| SOXX | 40% |

ANT (Anthropic, listed on Nasdaq on 2026-11-19) is also a named stock; the remaining conditions
are company events (OpenAI or Anthropic bankruptcy, OpenAI acquired) that have no direct price
signal and are modelled only through the equities (`docs/design.md`). The other 11 symbols are
context: hyperscalers, chip peers, sector ETFs and broad indices.

### 1.3 Cost hurdle

The design analysis (`docs/design.md`) set the bar before any model was built. On the June market a
round trip at the touch costs roughly the 3¢ spread plus about 1¢ of taker fee each way, so the
price has to move about 5¢ in the trade's favour before a taker position breaks even. Polymarket's
fee for this market type is `shares × 0.04 × p × (1 − p)`; makers pay nothing. Section 8 shows that
the typical move is far smaller than this hurdle, which is the main reason every strategy fails.

---

## 1b. System architecture

`pmedge` is a batch research pipeline. Every stage reads and writes day-partitioned Parquet tables
(`<root>/parquet/<table>/<YYYY-MM-DD>.parquet`, one file per US/Eastern trading date, `src/pmedge/store/io.py`),
so each stage can be rerun for a date range without touching the others. Three conventions hold throughout:

- **Time.** Every stored timestamp is UTC nanoseconds (`int64`). Session edges (09:30 open, 15:30 last entry,
  15:50 closing exit, 16:00 close) are Eastern wall-clock times converted per day by `src/pmedge/timeutil.py`,
  which also holds the NYSE 2026-2027 calendar. On early-close days (13:00 close) the last entry and closing exit
  keep the same distance before the close (12:30 and 12:50).
- **No look-ahead.** Order-book state at time `t` is the latest book whose receive time `ts_recv` is at or
  before `t` (`BookReplay.at`, `src/pmedge/store/book.py`). Equity features use only minute mids with
  `ts <= t` and daily bars strictly before the day (`src/pmedge/features/build.py`).
- **One config object.** All tunable settings come from a strict YAML schema (`src/pmedge/config.py`, unknown
  keys rejected). `config/default.yaml` is the June market and `config/december.yaml` the December market; the
  two differ only in market identity, data folder and tick size (Section 6.12). Experiments change settings
  with `Settings.with_overrides` and never edit the YAML.

Run outputs go to `<root>/runs/<run_id>/` (`report.md`, `results.json`, predictions, trade logs and the
`config.json` used). Curated copies are kept under `reports/`.

### 1b.1 Pipeline

```mermaid
flowchart LR
    subgraph SRC["External sources"]
        PMD["pmdata.dev L2 book files"]
        PMT["Polymarket Data API trades"]
        ALP["Alpaca REST: IEX quotes and daily bars"]
        LIVE["Live websockets: Polymarket CLOB and Alpaca IEX"]
    end
    subgraph ING["Ingestion"]
        I1["data/pmdata.py"]
        I2["data/pm_trades.py"]
        I3["data/alpaca_hist.py"]
        I4["record/*.py to raw JSONL"]
        I5["store/compact.py"]
    end
    subgraph STO["Parquet store, one file per ET day"]
        T1["pm_book_events"]
        T2["pm_trades"]
        T3["alpaca_mid_1m"]
        T4["daily_bars reference"]
        T5["pm_book_live, pm_trades_live, gaps"]
    end
    REPLAY["store/book.py: BookReplay"]
    FEAT["features/build.py: features table, 142 columns"]
    subgraph LAB["Labels"]
        L1["labels/triple_barrier.py: labels, labels_t*"]
        L2["labels/maker.py: maker_labels, maker_labels_none"]
        L3["labels/move.py: move_labels"]
    end
    QSIM["backtest/queue.py: QueueSim"]
    subgraph MOD["Walk-forward models"]
        M1["model/walkforward.py: XGBClassifier and isotonic calibration"]
        M2["model/regression.py: XGBRegressor and linear rescale"]
    end
    subgraph ENG["Backtest engines"]
        B1["backtest/engine.py: taker"]
        B2["backtest/maker_engine.py: maker and combined"]
        B3["backtest/move_engine.py: move"]
        SH["shared: fills.py, lots.py, exit.py, sizing.py, fees.py"]
    end
    REP["report/metrics.py and report/render.py"]
    OUT["runs and reports: report.md, results.json, charts"]
    QCHK["scripts/check_queue_live.py: queue model check"]

    PMD --> I1 --> T1
    PMT --> I2 --> T2
    ALP --> I3
    I3 --> T3
    I3 --> T4
    LIVE --> I4 --> I5 --> T5
    T5 -.-> QCHK
    T1 --> REPLAY
    REPLAY --> FEAT
    T3 --> FEAT
    T4 --> FEAT
    REPLAY --> L1
    REPLAY --> L3
    REPLAY --> QSIM
    T2 --> QSIM
    QSIM --> L2
    FEAT --> M1
    L1 --> M1
    L2 --> M1
    FEAT --> M2
    L3 --> M2
    M1 -->|"taker p_cal"| B1
    M1 -->|"taker and maker p_cal"| B2
    M2 -->|"pred_raw, pred_cal"| B3
    REPLAY --> ENG
    QSIM --> B2
    SH --- B1
    SH --- B2
    SH --- B3
    B1 --> REP
    B2 --> REP
    B3 --> REP
    REP --> OUT
```

The No book is never downloaded: Polymarket's Yes and No books are one order book (a Yes bid at `p` is a No ask
at `1 - p` for the same size), so `data/pmdata.py` mirrors the Yes book into a No book when it builds
`pm_book_events`. Data sources and table schemas are described in Section 2.

### 1b.2 Module map

Package `src/pmedge/`:

| Module | Responsibility | Key classes / functions |
|---|---|---|
| `config.py` | Strict YAML settings (pydantic, frozen, unknown keys rejected); dotted overrides; `.env` secrets | `Settings`, `MarketCfg`, `DataCfg`, `GridCfg`, `SessionCfg`, `TradingCfg`, `ModelCfg`, `XgbCfg`, `load_settings`, `Settings.with_overrides`, `secret` |
| `schemas.py` | Arrow schemas of every stored table (UTC ns timestamps) | `PM_BOOK_EVENTS`, `PM_TRADES`, `ALPACA_MID_1M`, `LABELS`, `PREDICTIONS`, `TRADE_LOG`, `EQUITY_DAILY`, `conform` |
| `timeutil.py` | UTC-ns helpers, Eastern session edges, NYSE calendar 2026-2027, decision grid | `Session`, `session_times`, `session_from_cfg`, `minute_grid`, `trading_days`, `prev_trading_day`, `et_ns`, `et_date` |
| `fees.py` | Taker fee, tick rounding, fee-aware taker exit price | `taker_fee`, `fee_per_share`, `to_tick`, `target_bid` |
| `data/http.py` | Rate limiter and GET with retries for the loaders | `RateLimiter`, `get_json` |
| `data/alpaca_hist.py` | Alpaca IEX quotes to 1-minute session mids; split-adjusted daily bars and ATH table | `mid_1m_for_day`, `MinuteSampler`, `fetch_daily_bars`, `ath_table` |
| `data/pm_trades.py` | Polymarket Data API trades to `pm_trades` (per ET date) | `fetch_trades`, `parse_trades`, `split_by_date` |
| `data/pmdata.py` | pmdata.dev L2 files (Yes book) to `pm_book_events` (Yes plus mirrored No) | `download`, `to_book_events`, `et_partitions` |
| `record/polymarket.py` | Live Polymarket market-channel websocket client (book, price_change, trades) | `PolymarketClient`, `LiveBook`, `parse_book`, `parse_changes`, `parse_trade` |
| `record/alpaca.py` | Live Alpaca IEX websocket client (quotes, trades), raw JSON kept | `AlpacaClient`, `parse_quote`, `parse_trade` |
| `record/writer.py` | Append-only hourly raw JSONL writer and gap log | `RawWriter`, `Clock`, `iter_raw_lines` |
| `record/keepawake.py` | Prevent Windows idle sleep while recording | `KeepAwake` |
| `store/io.py` | Parquet layout: one file per table per ET date | `table_path`, `write_day`, `read_days`, `available_days`, `reference_path` |
| `store/book.py` | Order-book replay from snapshots and changes; point-in-time lookups by `ts_recv`; top 20 levels per side kept | `Book`, `BookReplay` (`at`, `update_times`, `iter_updates`) |
| `store/compact.py` | Raw recorder JSONL to Parquet for one ET date, with REST and best-bid/ask checks | `compact_day`, `build_polymarket`, `build_alpaca`, `check_rest`, `check_bba` |
| `features/build.py` | One feature row per decision-grid minute (stocks, thresholds, book, time); validity flag | `build_features`, `missing_inputs`, `load_daily_bars` |
| `labels/triple_barrier.py` | Taker labels: buy at the ask at `t + latency`, 1 if the bid reaches the fee-aware target before the stop | `label_day`, `build_labels`, `load_replay`, `label_summary` |
| `labels/maker.py` | Maker labels: 1-share bid probe each minute through the queue model; markouts | `label_day_maker`, `build_maker_labels`, `maker_target`, `day_trades`, `maker_summary` |
| `labels/move.py` | Yes-midpoint move over 15/30/60 minutes (regression target) | `move_label_day`, `build_move_labels`, `yes_mid`, `HORIZONS` |
| `model/train.py` | Feature-column selection and the XGBoost classifier | `feature_columns`, `fit_xgb`, `predict`, `ConstantModel` |
| `model/calibrate.py` | Isotonic calibration and scoring | `Calibrator`, `brier`, `auc`, `reliability` |
| `model/walkforward.py` | Fold construction and walk-forward classification (one model per outcome per fold) | `Fold`, `make_folds`, `load_dataset`, `run_walkforward` |
| `model/regression.py` | Walk-forward regression of the midpoint move, linear rescale, fit statistics | `load_move_dataset`, `fit_regressor`, `linear_calibration`, `run_regression_walkforward`, `fit_stats` |
| `backtest/fills.py` | Taker fills against the replayed book, own fills deplete it until the next update | `BookLedger`, `AskQuote`, `Fill`, `NoBidError` |
| `backtest/queue.py` | Queue-position fill model for resting maker orders | `QueueSim`, `Tape`, `Order`, `FillEvent`, `level_size` |
| `backtest/lots.py` | Per-lot bookkeeping, partial closes, merge legs, realised equity | `Lot`, `Portfolio` |
| `backtest/sizing.py` | Fractional Kelly and fixed-size sizing with caps | `size_lot`, `kelly_f`, `loss_per_share`, `Size` |
| `backtest/exit.py` | Per-lot take-profit / stop on book updates; closing merge-vs-sell exit | `check_lot_exits`, `eod_exit` |
| `backtest/engine.py` | Event-driven taker backtest | `run_backtest`, `run_day`, `BacktestResult`, `dummy_predictions`, `save_run`, `summary` |
| `backtest/maker_engine.py` | Maker backtest (resting bids and asks via `QueueSim`); combined taker/maker chooser | `run_maker_backtest`, `run_maker_day` |
| `backtest/move_engine.py` | Backtest of the move regression (fixed size, horizon exit) | `MoveRule`, `run_move_backtest`, `run_move_day`, `round_trip_cost` |
| `report/metrics.py` | Strategy metrics, prediction metrics, capital at risk | `compute`, `lots`, `max_drawdown`, `prediction_metrics`, `capital_stats` |
| `report/render.py` | Markdown tables, equity charts, fold summaries, JSON output | `metrics_table`, `equity_chart`, `folds_summary`, `write_json` |
| `live/__init__.py` | Empty placeholder; the repository contains no live trading code | none |

Scripts (`scripts/`):

| Script | Stage | What it does |
|---|---|---|
| `load_pmdata.py` | Ingestion | Download released pmdata days, build `pm_book_events` (`--carry-book` for the December market) |
| `load_history.py` | Ingestion | Polymarket trades, Alpaca minute mids, daily bars |
| `record_live.py`, `start_recorder.ps1` | Ingestion (live) | Run the Polymarket and Alpaca recorders under a supervisor; PowerShell restart wrapper |
| `compact.py` | Store | Compact one day of raw JSONL into Parquet and check it against REST books |
| `check_coverage.py` | Store | Coverage report: book updates vs trades, book age on the grid, minute-mid completeness |
| `build_features.py` | Features | Build the `features` table for a date range |
| `build_labels.py` | Labels | Build taker (triple-barrier) labels |
| `build_maker_labels.py` | Labels | Build `maker_labels` (proportional cancel credit) and `maker_labels_none` |
| `train_walkforward.py` | Models | Walk-forward classifier for each window in the sweep |
| `run_backtest.py` | Backtest | Taker backtest from a predictions file, or random dummy predictions for engine checks |
| `run_all.py` | End-to-end (taker) | Features, labels, walk-forward 10/20/30, fill-fraction and book-age variants, oracle, report |
| `run_maker.py` | End-to-end (maker) | Walk-forward on maker labels, maker backtest for both cancel rules, oracle, position-cap sweep |
| `run_combined.py` | End-to-end (combined) | Taker only, maker only and combined, at 0.25¢ / 0.5¢ / 1¢ targets, model and perfect foresight |
| `run_move.py` | End-to-end (move) | Move labels, walk-forward regression per horizon and window, backtests, oracle, report |
| `threshold_sweep.py` | Sensitivity | Taker entry thresholds with fixed-size entries (Kelly off) |
| `oracle_sweep.py` | Upper bound | Taker rules with perfect foresight over a grid of targets and stops |
| `check_queue_live.py` | Validation | Checks the queue model's assumptions on a day of live recording (no orders placed) |

---

## 2. Data

The study combines three kinds of data: Polymarket order books (full L2 depth, every change), Polymarket
trades, and US equity quotes and daily bars from Alpaca. Historical data is pulled by batch loaders. A live
recorder captures the same feeds going forward. Everything is stored as day-partitioned Parquet with
fixed Arrow schemas (`src/pmedge/schemas.py`) and read back through one interface. Order books are
reconstructed with `BookReplay` (`src/pmedge/store/book.py`). Downstream code (features, labels, backtests)
reads only the stored tables and never calls an external API.

### 2.1 Data sources

| Source | Provides | Endpoint | Granularity | Auth (env var) | Latency / release lag | Feeds |
|---|---|---|---|---|---|---|
| pmdata.dev L2 history | Yes-token order book: a full `book` row at 00:00 UTC (and on later resubscribes), then every `price_change` | `GET https://api.pmdata.dev/v1/polymarket/l2/<YYYY>/<MM>/<DD>/<market_slug>.parquet`, header `api_key` | One Parquet file per market per UTC day. Every level change, microsecond timestamps (`timestamp` = exchange, `local_timestamp` = pmdata's receive time) | `PMDATA_API_KEY` | A UTC day is released once it is at least 21 days old (`RELEASE_LAG_DAYS = 21`). The free tier allows 600 downloads | `raw/pmdata/`, `pm_book_pmdata`, `pm_book_events` |
| Polymarket Data API v2 | Every fill for the market's condition id: price, size, side, outcome, token, transaction hash | `GET https://data-api.polymarket.com/v2/trades?condition=<condition_id>&limit=1000[&cursor=<next_cursor>]` | Per fill. Timestamps are whole seconds. Pages are newest first, with cursor pagination | none | No lag is enforced in code. The full history is fetched again on every run, at one request per 0.5 s at most | `raw/pm_trades/`, `pm_trades` |
| Alpaca historical quotes, IEX | IEX top-of-book quotes (bid, ask) for the stock universe | `GET https://data.alpaca.markets/v2/stocks/quotes?symbols=...&feed=iex` (multi-symbol) and `GET .../v2/stocks/{symbol}/quotes?...&sort=asc\|desc` | Tick quotes (nanosecond timestamps), downsampled to one row per symbol per minute | `ALPACA_API_KEY`, `ALPACA_SECRET_KEY` (sent as headers `APCA-API-KEY-ID` / `APCA-API-SECRET-KEY`) | The free plan blocks the latest 15 minutes and allows 200 calls/min. The loader runs at 185 calls/min and skips a day until 16 minutes after its close | `alpaca_mid_1m` |
| Alpaca historical daily bars | Split-adjusted daily OHLCV | `GET https://data.alpaca.markets/v2/stocks/bars?symbols=...&timeframe=1Day&adjustment=split&feed=sip` | 1 day | same as above | The SIP feed is tried first. On HTTP 401/403/422 the loader falls back to `feed=iex` | `reference/daily_bars.parquet`, `reference/ath.csv` |
| Polymarket CLOB market websocket (live) | `book` (full snapshot), `price_change`, `last_trade_price`, `tick_size_change`, `best_bid_ask` for the Yes and No tokens | `wss://ws-subscriptions-clob.polymarket.com/ws/market` | Every message. Exchange timestamps in ms, plus the recorder's own receive clock in ns | none (public) | Real time | `raw/polymarket/`, `pm_book_live`, `pm_trades_live` |
| Polymarket CLOB REST book (live) | Full book snapshot per token, including the hash of the last change | `GET https://clob.polymarket.com/book?token_id=<token>` | Polled every 300 s | none | Real time | `raw/polymarket/` (channel `rest_book`), `pm_rest_books` (validation only) |
| Alpaca IEX real-time stream (live) | IEX quotes (`T = q`) and trades (`T = t`) | `wss://stream.data.alpaca.markets/v2/iex` | Every message. RFC 3339 timestamps with up to ns precision | `ALPACA_API_KEY`, `ALPACA_SECRET_KEY` (in the websocket auth message) | Real time. The free plan allows one connection and 30 channel subscriptions | `raw/alpaca/`, `alpaca_quotes_live`, `alpaca_trades_live` |

Secrets are read from the repository's git-ignored `.env` file by `pmedge.config.secret`. `.env.example`
lists the three variable names. Keys are never logged or written to disk: the recorder stores only frames
it receives.

Two more notes on sources:

- Polymarket's own `/prices-history` endpoint is not used. It holds trade prices only, at coarse resolution.
- **Historical note.** Until 2026-12-06 the book history came from Predexon (trade-triggered snapshots).
  That source has been removed from the code and the data. Books now come only from pmdata.dev. Any
  report that mentions Predexon predates the switch (for example the book section of the committed
  `data/reports/coverage.md`).

### 2.2 Markets studied

Each market has its own config file and its own data root, so the two never share files. Settings are
validated by pydantic, and unknown keys are rejected (`src/pmedge/config.py`).

| | June market | December market |
|---|---|---|
| Question (`market.name`) | "AI bubble burst by June 30, 2027?" | "AI bubble burst in 2026?" |
| Config | `config/default.yaml` | `config/december.yaml` |
| Data root | `data/` | `data_dec/` |
| `condition_id` | `0x4e6916e7df7f81a6ffe55e512bc97942280f451ff133561f900f404177c52d89` | `0x857398c4502bc725fef7efb3cd503a30d3e18e486ab8173fdf505a76cf83b168` |
| `yes_token` | `54930692724987225021792924039023958542270805785463374293701614625470107640058` | `95143949049440805515065120245245136072200903084986833252741074455111459269340` |
| `no_token` | `71936550841475053029940117015615180678146539642252616248912784448487992809353` | `17769188746995805889009627485623784462879024540194570282917960402976991944943` |
| pmdata slug | `ai-bubble-burst-by-june-30-2027` | `ai-industry-downturn-by-december-31-2026-857` |
| Tick size (`market.tick_size`) | 0.01 (1¢) | 0.001 (0.1¢) |
| Market opened (`market.opened`) | 2026-09-22 | 2025-11-20 |
| `data.history_start` / `history_end` | 2026-09-22 / 2026-12-07 | 2026-03-16 / 2026-11-13 |
| Book days available (pmdata, trading days) | 39: 2026-09-22 to 2026-11-13 | 170: 2026-03-16 to 2026-11-13 (the first pmdata file is 2026-03-15, a Sunday) |
| Trades / minute mids loaded | 2026-09-22 to 2026-12-04 (53 trading days of mids) | Trades 2026-03-16 to 2026-11-13. Mids 2026-03-16 to 2026-12-04 (184 trading days) |
| `pm_trades` rows (local build) | 1,691 (1,027 Yes, 664 No) | 5,112 (1,943 Yes, 3,169 No) |

The 0.1¢ grid of the December market is visible in the data: 76% of its Yes-side book rows are at prices
that are not whole cents. The June book has none. Apart from the `market` block (which holds
`tick_size`) and the `data` block, every setting is the same in both configs.

The usable sample ends where the pmdata release lag ends. The last released file on 2026-12-06 was
UTC 2026-11-15, so both markets end at ET trading day 2026-11-13. Each later day is added once pmdata
releases it.

### 2.3 Stock universe

Both configs list the same 18 symbols (`symbols`), the same `named_stocks`, and the same resolution
`thresholds`. A threshold is the drop from the all-time-high close that counts toward resolution.

| Symbol | Named stock | Resolution threshold (drop from ATH close) | Live trades subscribed | Use in this codebase |
|---|---|---|---|---|
| NVDA | yes | 0.50 | yes | Basket member, distance to threshold, realized-vol symbol. Required for a valid feature row |
| SOXX | no | 0.40 | yes | Distance to threshold, SOXX minus QQQ spread, realized-vol symbol. Required for a valid feature row |
| TSM | yes | 0.50 | yes | Basket member, distance to threshold |
| ASML | yes | 0.50 | yes | Basket member, distance to threshold |
| AVGO | yes | 0.50 | yes | Basket member, distance to threshold |
| ANET | yes | 0.50 | yes | Basket member, distance to threshold |
| SMCI | yes | 0.50 | yes | Basket member, distance to threshold |
| ANT | yes | none | yes | Basket member, drop from its post-listing high. Listed 2026-11-19, so no rows exist before that date |
| MSFT | no | none | yes | Per-symbol return features |
| GOOGL | no | none | yes | Per-symbol return features |
| AMZN | no | none | yes | Per-symbol return features |
| META | no | none | yes | Per-symbol return features |
| ORCL | no | none | no (quotes only) | Per-symbol return features |
| AMD | no | none | no (quotes only) | Per-symbol return features |
| MU | no | none | no (quotes only) | Per-symbol return features |
| SMH | no | none | no (quotes only) | Per-symbol return features |
| QQQ | no | none | no (quotes only) | SOXX minus QQQ spread, per-symbol returns |
| SPY | no | none | no (quotes only) | Per-symbol return features |

Feature roles are summarised here only. Section 3 defines the features. Some facts about how each table
treats the universe:

- **Historical (`alpaca_mid_1m`).** All 18 symbols are loaded. On each day, only symbols that have a daily
  bar that day are requested, so ANT is absent before 2026-11-19 and the June-market days before it carry
  17 symbols.
- **Live (`record_live.py`).** IEX quotes are subscribed for all 18 symbols. Trades go only to the first
  `30 - 18 = 12` symbols in config order, because the free plan caps subscriptions at 30 (quotes and
  trades count separately). If the server answers 405 "symbol limit exceeded", the recorder drops trade
  subscriptions and keeps quotes.
- **Price used.** The equity price is the IEX quote midpoint, because that is the price a live system on
  the free plan sees. IEX is a single venue, so its top of book can be wider or staler than the
  consolidated NBBO. The build plan mentions an optional SIP cross-check, but no code implements it.

### 2.4 Time, calendar and session conventions

- **Timestamps.** Every stored timestamp is `int64` UTC nanoseconds since the Unix epoch. Eastern Time
  (`America/New_York`, via `zoneinfo`, never fixed offsets) appears only at the edges: config times,
  partition dates, and reports (`src/pmedge/timeutil.py`).
- **Two clocks per row.** Each row keeps `ts_exch`, the source's event time, and `ts_recv`, the time the
  data was received. Every book lookup is keyed on `ts_recv`.
  - For pmdata, `ts_recv` is pmdata's `local_timestamp`, the clock of pmdata's own collector.
  - For the live recorder, `ts_recv` is the recorder's `Clock`, which is strictly increasing within a
    process.
  - For Data API trades no receive time exists, so `ts_recv = ts_exch`, rounded to whole seconds.
- **Conversions.**
  - pmdata's naive microsecond datetimes are treated as UTC.
  - Polymarket websocket times are milliseconds and are multiplied by 10^6.
  - Alpaca RFC 3339 strings are parsed with all nine fractional digits kept.
  - A daily bar's `t` is midnight ET expressed in UTC. Its ET date is the bar date.
- **Trading calendar.** NYSE holidays and early closes are hard-coded for 2026 and 2027 in
  `timeutil.HOLIDAYS` / `EARLY_CLOSES`. The early closes are 2026-11-27, 2026-12-24 and 2027-11-26, at
  13:00 ET.
- **Session.** The configured times are `session_start` 09:30, `last_entry` 15:30 and `exit_time` 15:50 ET.
  On early-close days, `last_entry` and `exit_time` keep the same distance to the close, which gives
  12:30 and 12:50.
- **Grids.**
  - The decision grid is `grid.snapshot_interval_s = 60` s.
  - The stock minute grid runs from 09:30 to the close, inclusive: 391 points on a full day and 211 on an
    early close.
- **Hours recorded.** Polymarket trades 24/7, and all hours are stored. Session filters are applied
  downstream.

### 2.5 Storage layout

Both data roots are git-ignored (`/data/`, `/data_dec/` in `.gitignore`) and share one layout. All
Parquet I/O goes through `src/pmedge/store/io.py`:

- `write_day` conforms the frame to the table's Arrow schema when the table is registered in
  `schemas.TABLES`. It writes zstd-compressed Parquet to a `.tmp` file, then renames it atomically.
- `read_days` concatenates the partitions that exist and returns a typed empty frame when none do.
- `available_days` lists the partitions present.

```text
<root>/                                    data/ (June market) or data_dec/ (December market)
├── raw/
│   ├── pmdata/<UTC-date>.parquet          pmdata.dev files as downloaded, one per UTC day; never re-downloaded
│   ├── pm_trades/trades_<fetch-date>.json full Data API dump written by each trades load
│   ├── polymarket/<UTC-date>/<HH>.jsonl   live recorder: Polymarket frames, by UTC date and hour of ts_recv
│   ├── alpaca/<UTC-date>/<HH>.jsonl       live recorder: Alpaca IEX frames
│   ├── gaps.jsonl                         live recorder: one line per gap (append-only)
│   └── recorder.lock                      one recorder per raw folder
├── parquet/<table>/<YYYY-MM-DD>.parquet   one file per ET date per table
├── reference/
│   ├── daily_bars.parquet                 split-adjusted daily bars, all symbols
│   └── ath.csv                            all-time-high close and threshold price per symbol
├── reports/                               coverage.md, book_sources.csv, compact_check_<date>.md, queue_check_<date>.md
├── runs/<run_id>/                         model and backtest outputs (Sections 4 to 6)
└── logs/                                  recorder.log (live recorder) and redirected loader logs
```

`data/raw_check/` is a self-contained root with its own `raw/`, `parquet/`, `reports/` and `logs/`. It
holds a short test recording made with `--root data/raw_check`.

| Table (`parquet/<table>/`) | Written by | Partition key | Dates present |
|---|---|---|---|
| `pm_book_pmdata` | `scripts/load_pmdata.py` | ET calendar date of `ts_recv` | Every ET date covered by cached pmdata files, weekends included |
| `pm_book_events` | `scripts/load_pmdata.py` | ET calendar date | Trading days whose pmdata UTC file is cached, plus non-trading dates with partial pmdata rows. This is the canonical book table |
| `pm_trades` | `scripts/load_history.py` (step `trades`) | ET calendar date of `ts_exch` | Every calendar date in `[start, end]`. Days without trades get an empty file |
| `alpaca_mid_1m` | `scripts/load_history.py` (step `alpaca`) | ET trading date | Trading days only |
| `pm_book_live`, `pm_rest_books`, `pm_trades_live`, `alpaca_quotes_live`, `alpaca_trades_live`, `gaps` | `scripts/compact.py` | ET calendar date, 00:00 to 24:00 ET | Each date compacted from the live recorder |
| `features`, `labels`, `labels_t<N>`, `maker_labels`, `maker_labels_none`, `move_labels` | feature, label and run scripts | ET trading date | Derived tables. See Sections 3 to 5 |

Live tables have their own names so that compaction never overwrites the historical `pm_book_events` or
`pm_trades`. In `data_dec/`, the non-trading-date book partitions (152 files across `pm_book_events` and
`pm_book_pmdata`) were deleted in a one-off manual step listed in `data_dec/logs/deleted_book_days.txt`.
As a result, `data_dec/parquet/pm_book_events` holds exactly the 170 trading days.

### 2.6 Ingestion pipeline

#### Historical path

```mermaid
flowchart LR
  subgraph SRC_H["External sources, historical"]
    PMD["pmdata.dev L2 files"]
    DAPI["Polymarket Data API v2 trades"]
    AQ["Alpaca REST quotes, feed iex"]
    AB["Alpaca REST daily bars"]
  end
  subgraph LOAD_H["Loaders"]
    LPM["scripts/load_pmdata.py"]
    LHT["load_history.py, step trades"]
    LHA["load_history.py, step alpaca"]
    LHD["load_history.py, step daily"]
  end
  subgraph RAW_H["Raw cache"]
    RPMD["raw/pmdata/UTC_DATE.parquet"]
    RTR["raw/pm_trades/trades_FETCH_DATE.json"]
  end
  subgraph PQ_H["Parquet tables and reference files"]
    TPMD["pm_book_pmdata"]
    TBEV["pm_book_events"]
    TTR["pm_trades"]
    TMID["alpaca_mid_1m"]
    TDB["reference/daily_bars.parquet"]
    TATH["reference/ath.csv"]
  end
  PMD --> LPM --> RPMD
  RPMD -->|"Yes rows plus mirrored No rows, split by ET date"| TPMD
  TPMD -->|"released trading days, optional 00:00 ET carry-in"| TBEV
  DAPI --> LHT --> RTR
  RTR -->|"dedupe, split by ET date"| TTR
  AB --> LHD --> TDB
  LHD --> TATH
  TDB -.->|"symbols listed that day"| LHA
  AQ --> LHA -->|"last valid quote at or before each minute"| TMID
  TBEV --> REP["BookReplay"]
  REP --> DOWN["Features, labels, backtests"]
  TTR --> DOWN
  TMID --> DOWN
  TDB --> DOWN
  TBEV --> COV["scripts/check_coverage.py"]
  TTR --> COV
  TMID --> COV
```

**Order books (`src/pmedge/data/pmdata.py`, `scripts/load_pmdata.py`).**

1. Every released UTC day in range that is not yet cached is downloaded. Retries cover HTTP 429 and 5xx,
   with 5 attempts and exponential sleep. Files are written atomically and never fetched again.
2. `to_book_events` converts the files:
   - Each `book` row is exploded into one `snapshot` row per level.
   - Each `price_change` becomes one `change` row. `pc_side` BUY maps to `bid` and SELL to `ask`, and
     `pc_size` is the new total size at that price, so 0 removes the level.
   - Prices are rounded to 4 decimals.
   - The No book is then derived by mirroring, as described below.
3. The rows are split by the ET date of `ts_recv` into `pm_book_pmdata`.
4. `pm_book_events` is assembled per ET date. A trading day is used only if the UTC file for that date is
   cached; the 09:30 to 16:00 ET session always falls inside one UTC day. If it is not cached, any older
   `pm_book_events` file for that trading day is deleted, so no downstream step runs on another source.
   Non-trading dates with pmdata rows are written with source `pmdata_partial`.
5. With `--carry-book` (used for the December market, because older pmdata files do not open with a full
   book), each ET date starts with a synthetic `snapshot` at 00:00 ET. That snapshot is the previous
   date's closing book at full depth, with `ts_exch = ts_recv = 00:00 ET`. Rows of the day at exactly
   00:00 ET are dropped in favour of it. The June market is built without this option.
6. `reports/book_sources.csv` is written with one row per date: `date`, `trading_day`, `source`, `rows`, and
   `max_session_gap_min` (the longest interval between book updates within 09:30 to 16:00 ET, in minutes).

Polymarket's Yes and No books are one order book seen from two sides. A Yes bid at price p for s shares is
a No ask at 1 − p for s shares. pmdata records only the Yes token, so the No rows are derived from it:
`price = round(1 − p, 4)`, bid and ask are swapped, and `asset_id` is set to the No token. The
`pmdata.py` docstring records a check on 2026-12-06 against 249 No-token snapshots from a second source:
all 249 matched within 1 s.

**Trades (`src/pmedge/data/pm_trades.py`).**

- The full trade history of the condition id is paged through with the shared HTTP helper
  (`src/pmedge/data/http.py`). The helper uses a thread-safe rate limiter, plus exponential backoff with
  jitter on 429, 5xx and transport errors: 8 tries, honouring `Retry-After`, capped at 60 s.
- Exact duplicate fills are dropped. The duplicate key is (transaction hash, proxy wallet, token id, side,
  price, size, timestamp).
- `outcome` is mapped from the token id, falling back to the API's `outcome` field.
- Rows are written for each ET calendar date.
- `taker_side` is the API's `side` field, lower-cased. The code does not check whether the endpoint can
  return more than one row per fill, for example one per participant.

**Stock minute mids (`src/pmedge/data/alpaca_hist.py`).** For every minute `ts` on the session grid, the
loader stores the last valid IEX quote with quote time `<= ts`. A quote is valid when `bid > 0`, `ask > 0`
and `ask >= bid`; crossed and zero quotes are dropped first. Pulling the full IEX quote stream is
infeasible (SPY alone is several million quotes a day), so each day is sampled in three passes that give
the same answer:

1. **Window pass.** One multi-symbol request per grid minute, over the window `(ts − 2 s, ts]`
   (`WINDOW_S = 2`).
2. **Stream pass.** Any symbol still missing more than 30 minutes (`STREAM_IF_MISSING`) is streamed for the
   whole day, from 09:25 ET to the close, and downsampled in memory.
3. **Point pass.** Each minute still missing gets a single-symbol request sorted descending and ending at
   `ts`. It looks back up to 20 h (`FALLBACK_LOOKBACK_S`), reading at most 5 pages of 1,000 quotes.

Some operational details:

- Eight worker threads and two days in flight share one 185 calls/min budget. In the load logs, one
  trading day takes about 4 to 7 minutes.
- Existing day files are skipped; `--force` rebuilds them.
- The pass-3 lookback means a 09:30 value can come from an earlier session. `quote_ts` records this, and
  the coverage check counts it.

**Daily bars and ATH (`load_history.py`, step `daily`).**

- Split-adjusted daily bars are requested from 2015-01-01 for all symbols. The earliest stored bar is
  2016-01-04 in both data roots.
- Bars are deduplicated on (symbol, date), keeping the last.
- `ath.csv` gives each symbol's highest close as of the last bar loaded, with the threshold price
  `round(ath_close × (1 − threshold_drop), 4)`.
- `ath.csv` is informational only. The feature builder recomputes the previous close, the ATH close and
  the 30-day volatility from `daily_bars` using bars strictly before each day, so there is no look-ahead
  through the reference file.
- The bars are split-adjusted as of the fetch date. This is the usual vendor convention, and it does
  embed later split information.

Step order is fixed (`daily`, `trades`, `alpaca`), because the Alpaca step reads `daily_bars` to know which
symbols were listed on each day.

#### Live path

```mermaid
flowchart LR
  subgraph SRC_L["External sources, live"]
    PWS["Polymarket CLOB market websocket"]
    PRB["Polymarket CLOB REST book, every 300 s"]
    AWS["Alpaca IEX websocket"]
  end
  REC["scripts/record_live.py"]
  subgraph RAW_L["Raw, append-only JSONL"]
    RPM["raw/polymarket/UTC_DATE/HH.jsonl"]
    RAL["raw/alpaca/UTC_DATE/HH.jsonl"]
    RGP["raw/gaps.jsonl"]
  end
  CMP["scripts/compact.py, one ET date"]
  subgraph PQ_L["Parquet tables"]
    LBK["pm_book_live"]
    LRB["pm_rest_books"]
    LTR["pm_trades_live"]
    LAQ["alpaca_quotes_live"]
    LAT["alpaca_trades_live"]
    LGP["gaps"]
  end
  PWS --> REC
  PRB --> REC
  AWS --> REC
  REC --> RPM
  REC --> RAL
  REC -->|"disconnect or restart"| RGP
  RPM --> CMP
  RAL --> CMP
  RGP --> CMP
  CMP --> LBK
  CMP --> LRB
  CMP --> LTR
  CMP --> LAQ
  CMP --> LAT
  CMP --> LGP
  LBK --> RPL["BookReplay with gap flags"]
  LGP --> RPL
  RPL -->|"rebuilt book vs REST and server best bid or ask"| CHK["reports/compact_check_DATE.md"]
  LRB --> CHK
  RPL --> QCL["scripts/check_queue_live.py"]
  LTR --> QCL
```

**Recorder (`scripts/record_live.py`, `src/pmedge/record/`).** One asyncio process runs:

- the Polymarket websocket client and a REST poller (`polymarket.py`);
- the Alpaca IEX client (`alpaca.py`);
- a writer flush loop;
- a status line every 60 s.

Each client runs under a supervisor that restarts it 5 s after any crash, so a failure in one feed never
stops the other. `start_recorder.ps1` restarts the whole process 10 s after an unexpected exit. It stops
on exit code 0 (normal stop) or 3 (another recorder already holds `raw/recorder.lock`).
`keepawake.py` blocks Windows idle sleep while the recorder runs. It does not prevent sleep from closing
the lid.

| Aspect | Polymarket client | Alpaca client |
|---|---|---|
| Subscription | `{"assets_ids": [yes, no], "type": "market", "custom_feature_enabled": true}`. Both tokens are recorded directly, so the No book is not mirrored in live data | `{"action": "subscribe", "quotes": all 18, "trades": first 12}` after an `auth` message |
| Keep-alive | Sends text `PING` every 10 s. If nothing arrives (not even `PONG`) for 30 s, it reconnects | `websockets` ping every 20 s, timeout 30 s. Silence outside market hours is tolerated |
| Fresh snapshots | Every hour it sends an unsubscribe plus subscribe on the open connection, so each hourly raw file has a full `book` near its start. If no fresh book arrives within 20 s, it reconnects | n/a |
| Reconnect backoff | 1 s, doubling to 60 s. Reset after more than 60 s connected | 2 s, doubling to 60 s. Reset after more than 120 s. 60 s after error 406 (connection limit), 300 s after an authentication failure |
| REST cross-check | `GET /book` per token every 300 s, stored raw as channel `rest_book` (`rest_error` on failure) and compared with the in-memory book | n/a |
| Raw channels | `ws_market`, `rest_book`, `rest_error` | `iex` |

**Raw writer (`src/pmedge/record/writer.py`).**

- Each message becomes one JSON line, `{ts_recv, source, channel, payload}`, with `payload` being the frame
  exactly as received. Lines go to `raw/<source>/<UTC date>/<HH>.jsonl`, chosen by `ts_recv`.
- Files are append-only and never edited. Buffers are flushed every second and on hour rotation, and
  `fsync` runs every 10 s, so a crash loses about one second of data at most.
- Readers skip a truncated last line.
- The receive `Clock` is strictly increasing (+1 ns on ties). `BookReplay` groups rows by `ts_recv`, and
  Windows clocks can be coarse, so no two messages may share a `ts_recv`.

**Gap logging.** Gap lines go to `raw/gaps.jsonl` (schema `GAPS`):

- **Polymarket.** After a disconnect, both live books are marked untrusted. The gap runs from the last
  message received (including `PONG`) until a fresh `book` has arrived for both Yes and No. Reasons are
  `disconnect:<ExceptionClass>` or `disconnect:closed`.
- **Alpaca.** The gap runs from disconnect detection until the next subscription acknowledgement. Reasons
  are `disconnect:<ExceptionClass>`, `disconnect:closed` or `disconnect:auth:<code>`.
- **Restarts.** On restart, either client opens a gap with reason `recorder_restart`, starting at the last
  `ts_recv` already on disk for that source.

**Compaction (`src/pmedge/store/compact.py`, `scripts/compact.py`).** For one ET date (00:00 to 24:00 ET),
compaction reads the hourly raw files that overlap the day, plus a 3-hour lookback (`--lookback-hours`),
and writes six tables:

- **`pm_book_live`.** Each `book` message becomes `snapshot` rows and each `price_change` becomes `change`
  rows. One carried-in snapshot is added at 00:00 ET, rebuilt from the latest `book` plus later changes,
  so the day file replays on its own. The carry-in is skipped for an outcome whose state is untrusted, or
  when a Polymarket gap lies between that book and the day start.
- **`pm_rest_books`.** Every REST snapshot, as `snapshot` rows.
- **`pm_trades_live`.** From `last_trade_price` messages.
- **`alpaca_quotes_live`** and **`alpaca_trades_live`**.
- **`gaps`.** Every gap, from any source, that overlaps the day.

Output is deterministic: the same raw input produces byte-identical files.

### 2.7 Schemas

**Conventions for every table.**

- Timestamps are `int64` UTC ns.
- Polymarket prices are USD per share, in [0, 1], and are equivalent to implied probabilities.
- Polymarket sizes are shares (outcome tokens).
- Equity prices are USD.
- Equity sizes are shares. The recorder notes that sizes in the Alpaca v2 stream are shares.
- `schemas.conform` selects and casts columns to the declared schema, in order, and raises if a column is
  missing. Extra columns are dropped.
- None of the tables declares a primary key or uniqueness constraint. Ordering and uniqueness properties
  are listed per table where the code enforces them.

#### Raw recorder line (`RAW`, stored as JSONL, not Parquet)

| Column | Type | Unit | Description |
|---|---|---|---|
| `ts_recv` | int64 | UTC ns | Recorder receive time (strictly increasing within a process) |
| `source` | string | | `polymarket` or `alpaca` |
| `channel` | string | | `ws_market`, `rest_book` or `rest_error` (Polymarket). `iex` (Alpaca) |
| `payload` | string | | The websocket frame or REST body, verbatim |

#### pmdata raw file (external schema, `raw/pmdata/<UTC-date>.parquet`)

The columns below were observed in the cached files. Only the columns marked "used" are read.

| Column | Type | Used | Description |
|---|---|---|---|
| `market_slug` | string | | Market slug |
| `timestamp` | datetime[µs], naive UTC | yes, becomes `ts_exch` | Exchange time |
| `local_timestamp` | datetime[µs], naive UTC | yes, becomes `ts_recv` | pmdata's receive time |
| `event_type` | string | yes | `book` or `price_change`. These are the only two values in the cached files |
| `bid_prices`, `bid_sizes`, `ask_prices`, `ask_sizes` | list[float64] | yes (`book` rows) | Full depth per side |
| `pc_price`, `pc_size`, `pc_side` | float64, float64, string | yes (`price_change` rows) | Level price, new total size, BUY or SELL |
| `best_bid`, `best_ask` | float64 | | Server top of book |
| `new_tick_size`, `winning_outcome` | string | | Null in every cached file |

Cache contents:

| Data root | Files | UTC days | `book` rows | `price_change` rows |
|---|---|---|---|---|
| `data/` | 55 | 2026-09-22 to 2026-11-15 | 1,591 | 2,170,167 |
| `data_dec/` | 246 | 2026-03-15 to 2026-11-15 | 6,285 | 7,820,080 |

#### `pm_book_events` (`PM_BOOK_EVENTS`; also used by `pm_book_pmdata`, `pm_book_live`, `pm_rest_books`)

One row per price level per update.

| Column | Type | Unit | Description |
|---|---|---|---|
| `ts_exch` | int64 | UTC ns | Source event time: pmdata `timestamp`, or the websocket or REST `timestamp` (ms × 10^6). For carried-in snapshots, see the invariants below |
| `ts_recv` | int64 | UTC ns | Receive time: pmdata `local_timestamp`, or the recorder clock. This is the replay key |
| `asset_id` | string | | Token id (Yes or No token from the config) |
| `outcome` | string | | `yes` or `no` |
| `event` | string | | `snapshot` (a full book, one row per level) or `change` (one level update) |
| `side` | string | | `bid` or `ask` |
| `price` | float64 | USD/share | Level price. Rounded to 4 decimals in the pmdata path |
| `size` | float64 | shares | For `snapshot`, the size resting at the level. For `change`, the new total size at that price; `0` removes the level |

Invariants and ordering:

- **What counts as one update.** All rows sharing (`outcome`, `ts_recv`, `event`) form one atomic update.
  A full snapshot is all `snapshot` rows of one outcome at one `ts_recv`.
- **Sort order.** pmdata-derived tables are sorted by `ts_recv`, with snapshot rows placed before change
  rows that arrived at the same instant. `BookReplay` re-sorts the same way, so the property does not
  depend on file order.
- **No-side rows (pmdata path).** These are exact mirrors of the Yes rows, with the same `ts_exch` and
  `ts_recv`.
- **Carried-in snapshots.**
  - From `load_pmdata.py --carry-book`: `ts_exch = ts_recv = 00:00 ET`.
  - From compaction: `ts_recv = 00:00 ET`, and `ts_exch` is the last exchange time seen for that outcome.
- **`pm_rest_books`.** Contains only `snapshot` rows. The REST `hash` is used during the compaction check
  but is not stored, because `conform` drops it.
- **Table roles.**
  - `pm_book_pmdata` is an intermediate table.
  - `pm_book_events` is what every model and backtest reads.
  - `pm_book_live` is the live recorder's equivalent.

Rows per ET trading day in `pm_book_events` (both outcomes, from `book_sources.csv`) have a median of
54,624 for the June market and 50,148 for the December market.

#### `pm_trades` / `pm_trades_live` (`PM_TRADES`)

| Column | Type | Unit | Description |
|---|---|---|---|
| `ts_exch` | int64 | UTC ns | Trade time. The Data API gives whole seconds (block time). The live `last_trade_price` gives ms |
| `ts_recv` | int64 | UTC ns | Data API: equal to `ts_exch`. Live: recorder clock |
| `asset_id` | string | | Token id traded |
| `outcome` | string | | `yes` or `no` |
| `price` | float64 | USD/share | Fill price |
| `size` | float64 | shares | Fill size |
| `taker_side` | string | | `buy` or `sell`: the Data API `side`, or the `side` of the live `last_trade_price`, lower-cased |

Rows are sorted by (`ts_exch`, `asset_id`), and exact duplicates are removed in the Data API path. Because
Data API times are whole seconds and come from a different clock than pmdata's `ts_recv`, a trade can
appear a few seconds before or after the book change it caused. The maker queue model handles this
explicitly (Section 4).

#### `alpaca_mid_1m` (`ALPACA_MID_1M`)

| Column | Type | Unit | Description |
|---|---|---|---|
| `ts` | int64 | UTC ns | Grid minute, from 09:30 to the close inclusive (ET) |
| `symbol` | string | | Ticker |
| `bid_px` | float64 | USD | IEX bid of the quote used |
| `ask_px` | float64 | USD | IEX ask of the quote used |
| `mid` | float64 | USD | `(bid_px + ask_px) / 2` |
| `quote_ts` | int64 | UTC ns | Time of the quote used. Always `<= ts` |

Invariants:

- There is at most one row per (`symbol`, `ts`).
- Every row satisfies `bid_px > 0`, `ask_px > 0` and `ask_px >= bid_px`.
- A minute with no valid quote is absent, not null.
- Rows are sorted by (`symbol`, `ts`).
- Quote staleness is `ts − quote_ts`.

Row counts are 353,213 for the June market (53 days) and 1,223,960 for the December market (184 days).

#### `alpaca_quotes_live` (`ALPACA_QUOTES`)

| Column | Type | Unit | Description |
|---|---|---|---|
| `ts_exch` | int64 | UTC ns | Quote time `t` (RFC 3339, all fractional digits kept) |
| `ts_recv` | int64 | UTC ns | Recorder clock |
| `symbol` | string | | Ticker (`S`) |
| `bid_px` | float64 | USD | `bp` (0.0 if absent) |
| `bid_sz` | float64 | shares | `bs` |
| `ask_px` | float64 | USD | `ap` |
| `ask_sz` | float64 | shares | `as` |

The live quote tables are not filtered for validity. Consumers apply the same `bid > 0, ask > 0,
ask >= bid` rule as the historical sampler if they need it.

#### `alpaca_trades_live` (`ALPACA_TRADES`)

| Column | Type | Unit | Description |
|---|---|---|---|
| `ts_exch` | int64 | UTC ns | Trade time `t` |
| `ts_recv` | int64 | UTC ns | Recorder clock |
| `symbol` | string | | Ticker (`S`) |
| `px` | float64 | USD | Trade price `p` |
| `sz` | float64 | shares | Trade size `s` |
| `conditions` | string | | Trade condition codes `c`, comma-joined |

#### `gaps` (`GAPS`; also `raw/gaps.jsonl`)

| Column | Type | Unit | Description |
|---|---|---|---|
| `source` | string | | `polymarket` or `alpaca` |
| `start_ts` | int64 | UTC ns | Last message received before the disconnect, including `PONG` (Polymarket), the disconnect detection time (Alpaca), or the last line on disk (restart) |
| `end_ts` | int64 | UTC ns | When fresh books for both tokens arrived (Polymarket), or the subscription acknowledgement (Alpaca) |
| `reason` | string | | `recorder_restart`, `disconnect:<ExceptionClass>`, `disconnect:closed`, `disconnect:auth:<code>` |

A gap is written to every ET date it overlaps (`start_ts < day end` and `end_ts >= day start`). The
historical pmdata path produces no gap rows.

#### `reference/daily_bars.parquet` (`ALPACA_DAILY`)

| Column | Type | Unit | Description |
|---|---|---|---|
| `date` | date32 | ET date | Bar date |
| `symbol` | string | | Ticker |
| `open`, `high`, `low`, `close` | float64 | USD, split-adjusted | Daily OHLC |
| `volume` | float64 | shares | Daily volume |

Bars are unique on (`symbol`, `date`) and sorted by (`symbol`, `date`). The June root holds 46,710 rows,
18 symbols, from 2016-01-04 to 2026-12-04. The December root holds 46,461 rows, 17 symbols (no ANT bar
before the 2026-11-13 end), from 2016-01-04 to 2026-11-13.

#### `reference/ath.csv`

| Column | Type | Unit | Description |
|---|---|---|---|
| `symbol` | string | | Ticker (every config symbol, one row each) |
| `ath_close` | float64 | USD | Highest split-adjusted close up to the last bar loaded |
| `ath_date` | date | ET date | Date of that close |
| `threshold_drop` | float64 | fraction | From `thresholds`. Empty for symbols without a resolution threshold |
| `threshold_price` | float64 | USD | `round(ath_close × (1 − threshold_drop), 4)` |

Values for the seven threshold symbols are identical in both data roots:

| Symbol | ATH close | ATH date | Drop | Threshold price |
|---|---|---|---|---|
| NVDA | 239.24 | 2026-10-06 | 0.50 | 119.62 |
| SOXX | 218.34 | 2026-06-22 | 0.40 | 131.004 |
| TSM | 485.80 | 2026-10-05 | 0.50 | 242.90 |
| ASML | 1989.44 | 2026-06-30 | 0.50 | 994.72 |
| AVGO | 481.57 | 2026-06-02 | 0.50 | 240.785 |
| ANET | 216.74 | 2026-10-09 | 0.50 | 108.37 |
| SMCI | 118.81 | 2024-03-13 | 0.50 | 59.405 |

#### Derived tables (schemas listed here; semantics in Sections 3 to 6)

| Table | Schema in code | Columns (type) |
|---|---|---|
| `features` | `FEATURES_FIXED` (fixed part only) | `ts` (int64), one float64 column per feature (142 in the current build), `is_valid` (bool, last) |
| `labels`, `labels_t<N>` | `LABELS` | `ts` (int64), `outcome` (string), `entry_px` (float64), `entry_sz` (float64), `target_px` (float64), `stop_px` (float64), `label` (int8, 1 or 0), `exit_ts` (int64), `exit_reason` (string), `book_age_s` (float64, seconds since the book last changed). `N` is the profit target in hundredths of a cent, for example `labels_t50` = 0.5¢ |
| `maker_labels`, `maker_labels_none` | not in `schemas.py` | `ts`, `outcome`, `entry_px`, `queue_ahead`, `filled`, `fill_ts`, `fill_reason`, `target_px`, `stop_px`, `label`, `exit_reason`, `exit_ts`, `mark_1m`, `mark_5m`, `mark_15m`, `mark_60m`. The two tables use the proportional and the no-credit cancel rule |
| `move_labels` | not in `schemas.py` | `ts`, `mid`, `move_15m`, `move_30m`, `move_60m` |
| `predictions` | `PREDICTIONS` | `ts` (int64), `outcome` (string), `p_raw` (float64), `p_cal` (float64), `model_id` (string), `fold_id` (string) |
| `trade_log` | `TRADE_LOG` | `lot_id` (int64), `outcome` (string), `entry_ts` (int64), `entry_px` (float64), `shares` (float64), `entry_fee` (float64), `exit_ts` (int64), `exit_px` (float64), `exit_fee` (float64), `exit_reason` (string: `take_profit`, `stop`, `eod_merge`, `eod_sell`), `pnl` (float64, USD), `entry_book_age_s` (float64), `p_cal` (float64) |
| `equity_daily` | `EQUITY_DAILY` | `date` (date32), `pnl` (float64), `equity` (float64), `exposure` (float64), `n_trades` (int64) |

### 2.8 Order-book reconstruction: `BookReplay`

`BookReplay` (`src/pmedge/store/book.py`) answers one question: what did the Yes or No book look like at
time t? It works the same way for pmdata history and for live recordings, because both are stored as
`PM_BOOK_EVENTS`.

| Member | Behaviour |
|---|---|
| `BookReplay(events, gaps=None, depth=20)` | Builds a materialised sequence of book states per outcome from `PM_BOOK_EVENTS` rows. `depth` sets the levels kept per side in each stored state (`None` keeps all levels) |
| `BookReplay.from_days(root, days, gaps_source="polymarket")` | Reads `pm_book_events` and `gaps` for the given ET dates and keeps only Polymarket gaps |
| `.at(ts, outcome) -> Book \| None` | Returns the latest state with `ts_recv <= ts`, or `None` if nothing has been seen yet. Rows with a later `ts_recv` are never used, so there is no look-ahead |
| `.iter_updates(outcome, after, until)` | Yields every stored state with `after < ts_recv <= until`, in order. Used for exits and labels |
| `.update_times(outcome)` | Returns the `ts_recv` of every stored state |
| `Book` | Fields: `outcome`, `ts_book` (the `ts_recv` of the last update included), `bids` (best first), `asks` (best first), `ts_query`, `in_gap`. Properties: `best_bid`, `best_ask`, `bid_size`, `ask_size`, `spread`, `age_s = (ts_query − ts_book) / 1e9`, and `is_stale(stale_s)`, which is true if `in_gap` or `age_s > stale_s` |

Construction proceeds as follows:

1. Rows are stable-sorted by (`outcome`, `ts_recv`), with snapshots before changes at equal `ts_recv`.
2. Consecutive rows with the same `ts_recv` and `event` are applied as one update.
3. A `snapshot` clears both sides before its levels are applied. A `change` sets the level to the new
   total size, and a size `<= 0` removes it.
4. After each update, the top `depth` levels per side are stored. Every snapshot is stored. A change is
   stored only if it alters the visible top `depth` levels. As a result, `ts_book`, and therefore
   `age_s`, measures when the visible book last changed or was last observed in full.
5. Lookups use binary search on the stored `ts_recv` list.

**No side.** For pmdata, the No book is the mirrored Yes book described in 2.6, so No and Yes states share
timestamps exactly. For live recordings, the No book is the No token's own feed. The mirror identity can
therefore be tested on live data, although no script currently does so.

**Carry-forward of the opening book.** A replay of one day needs the book in force before that day's
first update. Three mechanisms provide it:

1. **Multi-day loading.** Labels load every ET date from the previous trading day through the target day
   (`labels.triple_barrier.replay_days`). Features load 7 calendar days back
   (`features.build.BOOK_LOOKBACK_DAYS = 7`).
2. **The pmdata `--carry-book` snapshot at 00:00 ET** (December market).
3. **The compaction carry-in snapshot at 00:00 ET** (live tables).

`load_replay` caches replays per (root, day) and invalidates the cache when an input file's mtime changes.

**Staleness settings.** `grid.stale_book_s = 30` and `Book.is_stale` exist for the live use case.
Historical decisions record `book_age_s` instead, and reports split results at `grid.old_book_report_s =
900` s. The `in_gap` flag is passed through to fills (`backtest/fills.py`), but pmdata history has no gap
rows, so it is always false there.

### 2.9 Data quality and validation

| Check | Code | What it verifies | Output |
|---|---|---|---|
| Book source and density | `scripts/load_pmdata.py` | Which source built each date (`pmdata` or `pmdata_partial`), row counts, and the longest interval between book updates inside 09:30 to 16:00 ET | `<root>/reports/book_sources.csv` |
| Historical coverage | `scripts/check_coverage.py` | (a) Each Polymarket trade against the nearest book update of the same token: share within 60 s, quantiles of the absolute gap, and a table of unmatched trades. (b) Per trading day: trades and Yes book updates in 09:30 to 16:00, and the book age on the minute grid from 09:30 to `last_entry` (median and max, share older than 15 min). (c) Yes book updates on weekends and holidays. (d) Per symbol for `alpaca_mid_1m`: days loaded, minutes missing against the expected grid, minutes whose quote is older than 60 s, the worst day, max quote age, and symbol-days with no rows | `<root>/reports/coverage.md` |
| Compaction against REST | `src/pmedge/store/compact.py` (`check_rest`, `check_bba`), run by `scripts/compact.py` | The live book rebuilt at full depth (`BookReplay(depth=None)`) must equal every 5-minute REST snapshot. The REST response carries the hash of the last change, which also appears on the matching `price_change`, so the comparison is made right after that message. Snapshots whose hash is absent from the stream are compared at REST arrival time. Top of book (price and size) is compared separately. The replayed best bid and ask must also equal the `best_bid` / `best_ask` the server attaches to every `price_change` | `<root>/reports/compact_check_<date>.md`. Exit code 1 unless every hash-matched snapshot and every best bid/ask comparison is identical |
| In-flight REST comparison | `PolymarketClient.on_rest` | Live, informational: each REST snapshot against the in-memory book, counted as `ok`, `diff` or `error` in the status line. Differences can be normal because updates are in flight | `recorder.log` |
| Queue-model inputs on live data | `scripts/check_queue_live.py` | On a compacted live day: whether trades at the best bid or ask show up as a level drop of at least half the trade size within ±2,000 ms, and with what lag; the share of best-level depletion caused by cancels rather than trades; and maker probe fill rates using live ms trades, Data API second-resolution trades and the pmdata-day averages. `--pmdata` adds the same day on pmdata's book once it is released | `<root>/reports/queue_check_<date>.md` |
| Mirror identity | documented in `src/pmedge/data/pmdata.py` | 249 of 249 No snapshots from a second source matched the mirrored pmdata book within 1 s (2026-12-06). This is a one-off check, not a script | — |

**Recorded results.**

- **Book update density** (`book_sources.csv`), measured as the longest interval between book updates
  within each session:

  | Market | Trading days | Median | p90 | Max | Days above 15 min |
  |---|---|---|---|---|---|
  | June | 39 | 1.9 min | 3.6 min | 28.6 min (2026-09-22, the market's first day) | 1 |
  | December | 170 | 3.0 min | 25.2 min | 97.6 min (2026-09-03) | 28 |

- **Stock mids, June market** (`data/reports/coverage.md`):
  - 53 of 53 trading days loaded, 912 symbol-days in all.
  - 139 minutes missing, all of them ANT minutes on its first listed days.
  - 75 minutes where the quote was more than 60 s older than the grid minute. AMD accounts for 31,
    ANET 20 and ASML 13. The largest age is 201 s (AMD).
  - ANT has no rows on the 42 symbol-days before its listing.
  - The book sections of that file predate the switch to pmdata; rerun `check_coverage.py` to refresh
    them.
- **Compaction check, test recording** (2026-12-06, a short Sunday run in `data/raw_check/`):
  - 4 of 4 REST snapshots were matched by hash and identical at full depth.
  - Top of book was identical in 4 of 4.
  - Best bid and ask were identical on 178 of 178 `price_change` messages.

**How missing data is handled.**

- **Book days.** A trading day enters `pm_book_events` only once pmdata has released its UTC file. Until
  then, the date is absent and any older file for it is deleted. Downstream steps run only on days where
  all their inputs exist:
  - The feature builder needs the day's `alpaca_mid_1m`, at least one `pm_book_events` partition in its
    7-day lookback, and `daily_bars`.
  - Walk-forward uses the intersection of days with `features` and with the label table.
- **Non-trading-date leftovers.** The stale-file removal applies to trading days only. In `data/`, five
  non-trading-date `pm_book_events` files after the pmdata range (2026-11-21, -22, -26, -28, -29) were
  not produced by the current pipeline, since `pm_book_pmdata` ends on 2026-11-15. They are rewritten
  when pmdata releases those dates. They do not affect any day built so far, because all features and
  labels end on 2026-11-13.
- **Stock minutes.** Missing minutes are absent rows. A symbol not listed on a day (no daily bar) is not
  requested. Days whose session ended less than 16 minutes ago are skipped.
- **Live gaps.** Gaps are logged rather than filled. `BookReplay` flags any query inside a Polymarket gap
  (`in_gap`), and the compaction carry-in refuses to carry a book across a gap.

### 2.10 Operations

Each script takes `--config`; the default is `config/default.yaml` (June market, `data/`). Use
`config/december.yaml` for the December market (`data_dec/`). Keys must be present in `.env`.

```powershell
# Historical load, June market
uv run python scripts/load_history.py --start 2026-09-22 --end 2026-12-04            # steps daily, trades, alpaca
uv run python scripts/load_history.py --only trades                                  # subset: daily,trades,alpaca; --force rebuilds minute files
uv run python scripts/load_pmdata.py --start 2026-09-22 --end 2026-12-07             # books; only released days download
uv run python scripts/check_coverage.py --start 2026-09-22 --end 2026-12-04          # writes data/reports/coverage.md

# Historical load, December market
uv run python scripts/load_history.py --config config/december.yaml                  # dates from the config
uv run python scripts/load_pmdata.py --config config/december.yaml --start 2026-03-15 --end 2026-11-14 --carry-book
```

```powershell
# Live recorder (restarts itself on a crash; Ctrl+C stops it)
powershell -ExecutionPolicy Bypass -File scripts\start_recorder.ps1
uv run python scripts/record_live.py --root data/raw_check --duration-s 300          # short test run into a separate root

# After the ET day has ended
uv run python scripts/compact.py --date 2026-12-07                                    # live tables + compact_check report
uv run python scripts/check_queue_live.py --date 2026-12-07                           # add --pmdata once pmdata releases the day
```

Recorder options:

- `--rest-every-s` (default 300), `--resub-every-s` (3600), `--status-every-s` (60), `--no-alpaca`,
  `--no-polymarket`, and `--config`. The recorder records the market of the config it is given.
- Only one recorder can run per raw folder.
- Alpaca's free plan allows one stream connection per account. A second recorder (for example for the
  other market) must therefore run with `--no-alpaca`, or it will hit error 406.
- Healthy status lines report Polymarket as `connected` with `trusted` books and Alpaca as `subscribed`.

## 3. Features and labels

Both classification models (Section 4) share one feature matrix, built per trading day by
`build_features` in `src/pmedge/features/build.py` and stored as `parquet/features/<day>.parquet`
under the market's data root (`data/` for the June market, `data_dec/` for the December market).
They differ only in the label they are trained on: the taker triple-barrier label
(`src/pmedge/labels/triple_barrier.py`) or the maker resting-bid label (`src/pmedge/labels/maker.py`).
The input tables (`alpaca_mid_1m`, `pm_book_events`, `pm_trades`, `reference/daily_bars.parquet`)
are described in Section 2 Data.

### 3.1 Decision grid

| Item | Value | Source |
|---|---|---|
| Grid step | 60 s (`grid.snapshot_interval_s: 60`) | `config/default.yaml`, `config/december.yaml` |
| Feature grid | `session_start` to `exit_time` inclusive: 09:30 to 15:50 ET, 381 rows per day | `build_features`, `timeutil.minute_grid` |
| Label / decision grid | `session_start` to `last_entry` inclusive: 09:30 to 15:30 ET, 361 rows per day per outcome | `label_day`, `label_day_maker` |
| Outcomes | `yes`, `no` (one label row per grid time per outcome) | `OUTCOMES` in both label modules |
| Early-close days | close 13:00 ET; `last_entry` and `exit_time` keep their distance to the close (12:30, 12:50) | `timeutil.session_times` |
| Order latency | 500 ms (`trading.latency_ms`) | config |

Features and labels are joined on `ts` (an inner join in `load_dataset`, `src/pmedge/model/walkforward.py`),
so only the 361 entry-window minutes per day reach the classifiers; feature rows between 15:31 and
15:50 ET are not joined to any classification label. `docs/design.md` describes a 5-second grid; the
code and both configs use 60 seconds ("deadline build" comment in the YAML).

### 3.2 As-of rules and leakage controls

Every feature value at grid time $t$ uses only data observable at or before $t$:

| Input | As-of rule | Code |
|---|---|---|
| Equity midpoints (`alpaca_mid_1m`) | Lookup by `ts` with `searchsorted(side="right") - 1`, i.e. the last row with `ts <= t`. Each row is itself the last valid IEX quote with quote time `<= ts` (`src/pmedge/data/alpaca_hist.py`). Rows before `session_start` are discarded. | `_MidSeries.asof`, `_mid_series` |
| Polymarket books (`pm_book_events`) | `BookReplay.at(t)` returns the latest book state with `ts_recv <= t` (receive time, not exchange time). | `src/pmedge/store/book.py` |
| Daily bars (`daily_bars`) | Only bars with `date < day` (strictly before the trading day). | `_daily_stats` |

The labels are formed from data after $t$, but the entry itself is lagged: the taker label buys from the
book in force at $t + 500$ ms, and the maker label places its bid at $t + 500$ ms. The decision therefore
never sees the book it trades against. Label horizons end at `exit_time` (15:50 ET) of the same day, and
walk-forward folds are whole trading days, so no label spans a train/test boundary (Section 4.2). Label
bookkeeping columns (`entry_px`, `entry_sz`, `target_px`, `stop_px`, `exit_ts`, `exit_reason`, the label's
`book_age_s`) are never features: `load_dataset` selects only `ts`, `outcome`, `label` and the label's book age
(renamed `book_age_s_label`), and `NON_FEATURES` in `src/pmedge/model/train.py` excludes them a second time.

### 3.3 Missing data and row validity

- **Equity side.** After all equity, cross-sectional, threshold and ANT features are computed, every `NaN`,
  `+inf` and `-inf` among them is replaced by `0.0` (`np.nan_to_num`). This covers a symbol with no session
  midpoint yet, a symbol with no daily history (no previous close, no all-time high, no 30-day volatility),
  and every `ANT` column before ANT has data. A zero therefore means both "no move" and "not observed"; the
  only explicit observation flag is `has_ant`.
- **Lookback clamping.** A lookup at $t - k$ minutes is clamped to the symbol's first session midpoint, so in
  the first $k$ minutes after the first quote, `ret_{k}m_*` equals the return since that first midpoint.
- **Polymarket side.** Book columns stay `NaN` until a Yes (respectively No) book exists in the replay,
  which loads book events from 7 calendar days before the day onward (`BOOK_LOOKBACK_DAYS = 7`) so the last
  book carries over nights and weekends. An empty side is filled with the price bound: missing best bid `0.0`,
  missing best ask `1.0`.
- **Validity mask.** `is_valid = have_books & have_mids & in_session`, where `have_books` requires a non-NaN
  `pm_yes_mid` and `pm_no_bid`, `have_mids` requires that both `NVDA` and `SOXX` (`REQUIRED_SYMBOLS`) have a
  session midpoint at or before $t$, and `in_session` requires `session_start <= t <= close`. Only valid rows
  enter `load_dataset`; valid rows contain no `NaN`.
- **Days.** `missing_inputs` skips a day (no features, no labels) if `alpaca_mid_1m` for the day, any
  `pm_book_events` partition in the 8-day book window, or the `daily_bars` reference file is absent.

### 3.4 Normalisation

No standardisation, winsorisation or rank transform is applied. The estimator is a gradient-boosted tree
ensemble (Section 4.1), whose splits are invariant to monotone transforms of individual features. Scale
comparability is built into the definitions instead: equity features are natural-log returns, `thr_dist_vol_*`
divides distance by 30-day daily volatility, and `pm_yes_imbalance` is a bounded ratio in $[-1, 1]$.
Polymarket prices are in dollars per share on $[0, 1]$; sizes and depths are raw share counts.

### 3.5 Feature catalogue

Notation: $m_s(t)$ is the as-of midpoint of symbol $s$ at $t$ (Section 3.2); $m_s^{open}$ is its first session
midpoint (the 09:30 row of `alpaca_mid_1m`, which holds the last IEX quote at or before 09:30:00);
$C_s^{prev}$, $C_s^{ATH}$ and $\sigma_s^{30d}$ come from daily closes strictly before the day; $d_s$ is the
resolution drop in `thresholds`. Symbol lists come from the config, identical in both markets:

- `symbols` (18): NVDA, SOXX, TSM, ASML, AVGO, ANET, SMCI, ANT, MSFT, GOOGL, AMZN, META, ORCL, AMD, MU, SMH, QQQ, SPY
- `named_stocks` (7): NVDA, TSM, ASML, AVGO, ANET, SMCI, ANT
- `thresholds` (7): NVDA 0.50, SOXX 0.40, TSM 0.50, ASML 0.50, AVGO 0.50, ANET 0.50, SMCI 0.50
- `RET_HORIZONS = (1, 5, 30)` minutes; `VOL_HORIZONS = (5, 30)` minutes; `VOL_SYMBOLS = ("NVDA", "SOXX")`

#### Feature table

| # | Column (pattern) | Expansion | Count | Family | Definition | Lookback | Units | Source table |
|---|---|---|---|---|---|---|---|---|
| 1 | `ret_1m_{sym}` | 18 `symbols` | 18 | Equity returns | $\ln(m_s(t) / m_s(t-1\text{ min}))$ | 1 min | log return | `alpaca_mid_1m` |
| 2 | `ret_5m_{sym}` | 18 `symbols` | 18 | Equity returns | $\ln(m_s(t) / m_s(t-5\text{ min}))$ | 5 min | log return | `alpaca_mid_1m` |
| 3 | `ret_30m_{sym}` | 18 `symbols` | 18 | Equity returns | $\ln(m_s(t) / m_s(t-30\text{ min}))$ | 30 min | log return | `alpaca_mid_1m` |
| 4 | `ret_open_{sym}` | 18 `symbols` | 18 | Equity returns | $\ln(m_s(t) / m_s^{open})$ | since 09:30 | log return | `alpaca_mid_1m` |
| 5 | `ret_prevclose_{sym}` | 18 `symbols` | 18 | Equity returns | $\ln(m_s(t) / C_s^{prev})$ | since previous close | log return | `alpaca_mid_1m`, `daily_bars` |
| 6 | `basket_{k}` | $k \in$ {`ret_1m`, `ret_5m`, `ret_30m`, `ret_open`, `ret_prevclose`} | 5 | Cross-sectional | Equal-weight mean of return $k$ (rows 1 to 5) over the 7 `named_stocks`, ignoring symbols with `NaN` (`NaN` then 0 if none observed) | as $k$ | log return | `alpaca_mid_1m`, `daily_bars` |
| 7 | `soxx_qqq_{k}` | same 5 values of $k$ | 5 | Cross-sectional | $k$ of SOXX minus $k$ of QQQ (semiconductors relative to Nasdaq-100) | as $k$ | log return | `alpaca_mid_1m`, `daily_bars` |
| 8 | `thr_dist_{sym}` | 7 `thresholds` keys | 7 | Resolution distance | $\ln\big(m_s(t) / (C_s^{ATH}(1-d_s))\big)$; positive = above the resolution price | ATH over all stored daily bars before the day | log distance | `alpaca_mid_1m`, `daily_bars` |
| 9 | `thr_dist_vol_{sym}` | 7 `thresholds` keys | 7 | Resolution distance | `thr_dist_{sym}` / $\sigma_s^{30d}$, where $\sigma_s^{30d}$ is the sample std (ddof 1) of the last 30 daily close-to-close log returns; 0 if $\sigma$ missing | 30 trading days | daily std units | `alpaca_mid_1m`, `daily_bars` |
| 10 | `thr_n_within_5pct` | single | 1 | Resolution distance | Count of the 7 threshold symbols with $m_s(t)/(C_s^{ATH}(1-d_s)) - 1 < 0.05$ (`NEAR_THRESHOLD`); also counts symbols already below the threshold | as row 8 | count, 0 to 7 | `alpaca_mid_1m`, `daily_bars` |
| 11 | `ant_drop_ath_close` | single | 1 | ANT | $\ln(m_{ANT}(t) / C_{ANT}^{ATH})$ | daily bars before the day | log return | `alpaca_mid_1m`, `daily_bars` |
| 12 | `ant_drop_intraday_max` | single | 1 | ANT | $\ln(m_{ANT}(t) / \max_{u \le t} m_{ANT}(u))$, max over session midpoints so far | since 09:30 | log return | `alpaca_mid_1m` |
| 13 | `has_ant` | single | 1 | ANT | 1 if an ANT midpoint exists at $t$, else 0 | point | indicator | `alpaca_mid_1m` |
| 14 | `rvol_{h}m_{sym}` | $h \in$ {5, 30} x {NVDA, SOXX} | 4 | Equity volatility | $\sqrt{\sum_{j=0}^{h-1} r_{t-j}^2}$ with $r_{t-j}$ the 1-minute log return of the as-of midpoint ending at $t - j$ min (not annualised, not demeaned) | 5 or 30 min | log return | `alpaca_mid_1m` |
| 15 | `pm_yes_bid` | single | 1 | Polymarket book | Yes best bid (0 if no bids) | point | USD per share | `pm_book_events` |
| 16 | `pm_yes_ask` | single | 1 | Polymarket book | Yes best ask (1 if no asks) | point | USD per share | `pm_book_events` |
| 17 | `pm_yes_mid` | single | 1 | Polymarket book | (`pm_yes_bid` + `pm_yes_ask`) / 2 | point | USD per share | `pm_book_events` |
| 18 | `pm_yes_spread` | single | 1 | Polymarket book | `pm_yes_ask` - `pm_yes_bid`, rounded to 6 decimals | point | USD per share | `pm_book_events` |
| 19 | `pm_yes_bid_sz` | single | 1 | Polymarket book | Size at the Yes best bid | point | shares | `pm_book_events` |
| 20 | `pm_yes_ask_sz` | single | 1 | Polymarket book | Size at the Yes best ask | point | shares | `pm_book_events` |
| 21 | `pm_no_bid` | single | 1 | Polymarket book | No best bid (0 if no bids) | point | USD per share | `pm_book_events` |
| 22 | `pm_no_ask` | single | 1 | Polymarket book | No best ask (1 if no asks) | point | USD per share | `pm_book_events` |
| 23 | `pm_no_bid_sz` | single | 1 | Polymarket book | Size at the No best bid | point | shares | `pm_book_events` |
| 24 | `pm_no_ask_sz` | single | 1 | Polymarket book | Size at the No best ask | point | shares | `pm_book_events` |
| 25 | `pm_yes_imbalance` | single | 1 | Polymarket book | (`pm_yes_bid_sz` - `pm_yes_ask_sz`) / (`pm_yes_bid_sz` + `pm_yes_ask_sz`); 0 if both are 0 | point | ratio in [-1, 1] | `pm_book_events` |
| 26 | `pm_yes_depth_bid_5c` | single | 1 | Polymarket book | Sum of Yes bid sizes at prices $\ge$ best bid - 0.05 (`DEPTH_BAND`), over the visible top 20 levels | point | shares | `pm_book_events` |
| 27 | `pm_yes_depth_ask_5c` | single | 1 | Polymarket book | Sum of Yes ask sizes at prices $\le$ best ask + 0.05, over the visible top 20 levels | point | shares | `pm_book_events` |
| 28 | `pm_book_age_s` | single | 1 | Polymarket book | $t$ minus `ts_recv` of the last stored Yes book state | point | seconds | `pm_book_events` |
| 29 | `pm_yes_mid_chg_prev` | single | 1 | Polymarket book dynamics | Yes mid of the latest book update minus Yes mid of the update before it (indexed by update, not by clock time; 0 if there is no earlier update) | 1 book update | USD per share | `pm_book_events` |
| 30 | `pm_yes_mid_chg_open` | single | 1 | Polymarket book dynamics | Yes mid of the latest update minus Yes mid of the book in force at 09:30 (or the first book of the session if none existed at 09:30) | since 09:30 | USD per share | `pm_book_events` |
| 31 | `pm_n_updates_today` | single | 1 | Polymarket book dynamics | Number of distinct stored book-state timestamps (Yes and No combined) from 00:00 ET of the day through $t$ | since 00:00 ET | count | `pm_book_events` |
| 32 | `minutes_since_open` | single | 1 | Time of day | $(t - \text{session start}) / 60$ s | point | minutes | session calendar |
| 33 | `minutes_to_close` | single | 1 | Time of day | (close $- t$) / 60 s, close = 16:00 ET or 13:00 ET on early closes | point | minutes | session calendar |
| 34 | `day_of_week` | single | 1 | Calendar | Python `weekday()`: 0 = Monday to 4 = Friday | point | integer as float | session calendar |

A "book update" is a stored replay state: `BookReplay` keeps every snapshot and every change that alters the
visible top 20 levels on a side (`depth=20`). For pmdata history the No book is the mirror of the Yes book
(config comment: "Yes book; the No book is its mirror"; see Section 2 Data), so on those days the four
`pm_no_*` columns are deterministic transforms of the Yes columns ($\text{no\_bid} = 1 - \text{yes\_ask}$,
$\text{no\_ask} = 1 - \text{yes\_bid}$, sizes swapped) and carry no independent information.

#### Feature counts by family

| Family | Columns |
|---|---|
| Equity returns, per symbol (5 kinds x 18 symbols) | 90 |
| Cross-sectional (basket and SOXX minus QQQ, 2 x 5) | 10 |
| Resolution distance (2 x 7 + 1) | 15 |
| ANT | 3 |
| Equity volatility (2 horizons x 2 symbols) | 4 |
| Polymarket book and book dynamics (`BOOK_COLS`) | 17 |
| Time of day and calendar | 3 |
| **Total model features** | **142** |

The frame also holds `ts` (int64) and `is_valid` (bool), which are not features. The count of 142 is
confirmed by every saved `features.json` of the December runs (`data_dec/runs/dec_taker/w*/`,
`data_dec/runs/dec_maker/*/w*/`, `data_dec/runs/dec_combined/*/`) and of the June maker run.

#### Full ordered list (as written to `features.json`)

```text
Equity returns (90): for sym in NVDA SOXX TSM ASML AVGO ANET SMCI ANT MSFT GOOGL AMZN META ORCL AMD MU SMH QQQ SPY:
  ret_1m_{sym}, ret_5m_{sym}, ret_30m_{sym}, ret_open_{sym}, ret_prevclose_{sym}
Cross-sectional (10):
  basket_ret_1m, soxx_qqq_ret_1m, basket_ret_5m, soxx_qqq_ret_5m, basket_ret_30m, soxx_qqq_ret_30m,
  basket_ret_open, soxx_qqq_ret_open, basket_ret_prevclose, soxx_qqq_ret_prevclose
Resolution distance (15):
  thr_dist_NVDA, thr_dist_vol_NVDA, thr_dist_SOXX, thr_dist_vol_SOXX, thr_dist_TSM, thr_dist_vol_TSM,
  thr_dist_ASML, thr_dist_vol_ASML, thr_dist_AVGO, thr_dist_vol_AVGO, thr_dist_ANET, thr_dist_vol_ANET,
  thr_dist_SMCI, thr_dist_vol_SMCI, thr_n_within_5pct
ANT (3):
  ant_drop_ath_close, ant_drop_intraday_max, has_ant
Equity volatility (4):
  rvol_5m_NVDA, rvol_30m_NVDA, rvol_5m_SOXX, rvol_30m_SOXX
Polymarket book (17):
  pm_yes_bid, pm_yes_ask, pm_yes_mid, pm_yes_spread, pm_yes_bid_sz, pm_yes_ask_sz,
  pm_no_bid, pm_no_ask, pm_no_bid_sz, pm_no_ask_sz, pm_yes_imbalance, pm_yes_depth_bid_5c,
  pm_yes_depth_ask_5c, pm_book_age_s, pm_yes_mid_chg_prev, pm_yes_mid_chg_open, pm_n_updates_today
Time (3):
  minutes_since_open, minutes_to_close, day_of_week
```

#### Feature caveats

- **ANT coverage.** ANT (Anthropic) listed on Nasdaq on 2026-11-19 (`docs/design.md`). Both markets' evaluated
  samples end on 2026-11-13 (the last released pmdata day), so on every evaluated row `ret_*_ANT`, `ant_drop_*`
  and `has_ant` are 0 and ANT drops out of the `basket_*` mean. On later days the ANT features become non-zero
  from the listing date, and `ant_drop_ath_close` stays 0 until ANT has at least one daily bar before the day.
- **All-time high.** $C^{ATH}$ is the maximum split-adjusted close in the stored `daily_bars` file
  (documented in `src/pmedge/store/io.py` as going back to 2015), not a listing-to-date maximum.
- **Zero fill.** Because missing equity values become 0, a tree cannot distinguish "flat" from "unobserved"
  except through `has_ant` and the time features.
- **Market-independent constants.** `DEPTH_BAND = 0.05` is fixed in code; on the December market (tick 0.001)
  it covers 50 ticks, on the June market (tick 0.01) 5 ticks.

### 3.6 Taker label: triple barrier

`label_day` (`src/pmedge/labels/triple_barrier.py`) answers, for every grid time $t$ in
[09:30, 15:30] ET and each outcome $o \in$ {yes, no}: *if a taker buys $o$ at the best ask now, does the
best bid reach the fee-aware target before the stop, by 15:50 ET?*

Parameters (identical in `config/default.yaml` and `config/december.yaml`):

| Parameter | Config key | Value |
|---|---|---|
| Profit per share after both fees | `trading.profit_per_share` | 0.01 (1 cent; changed from 0.03 on Dec 6 per the config comment) |
| Stop distance below entry | `trading.stop_distance` | 0.06 |
| Taker fee rate | `trading.fee_rate` | 0.04 |
| Latency | `trading.latency_ms` | 500 ms |
| Vertical barrier | `session.exit_time` | 15:50 ET |
| Last entry | `session.last_entry` | 15:30 ET |
| Tick size | `market.tick_size` | 0.01 (June), 0.001 (December) |

**Fee.** Polymarket's taker fee per share at price $p$ is (`src/pmedge/fees.py`)

```math
\phi(p) = r \, p \, (1 - p), \qquad r = 0.04 .
```

**Entry.** The label uses the book of outcome $o$ at $t_f = t + 500$ ms: $e$ = its best ask. If no book or no
ask exists at $t_f$, no label row is written for $(t, o)$.

**Upper barrier.** The target is the lowest price $P$ on the tick grid, searched upward from $e$, at which
selling into the bid clears the entry price, both fees and the profit:

```math
P^{*}(e) = \min \{ P \in \text{tick grid},\ P \ge e \ :\ P - \phi(P) \ \ge\ e + \phi(e) + \pi \}, \qquad \pi = 0.01 .
```

If no $P \le 1$ qualifies, $P^{*} = +\infty$ and the row can only be labelled 0. Worked examples:
December market, $e = 0.150$ (tick 0.001) gives $P^{*} = 0.171$ (2.1 cents above entry); June market,
$e = 0.75$ (tick 0.01) gives $P^{*} = 0.78$ (3 cents above entry).

**Lower barrier.** $S(e) = \text{round\_to\_tick}(e - 0.06)$. (The label does not floor $S$ at 0; the backtest
does. For $e < 0.06$ the stop is unreachable in both.)

**Path.** Iterate over every stored book state of outcome $o$ with $t_f < \texttt{ts\_recv} \le$ 15:50 ET. For
each state with a best bid $b$: if $b \le S$ the label is 0 (`stop`); else if $b \ge P^{*}$ the label is 1
(`take_profit`). The stop is checked first, so it wins a tie. If neither barrier is touched, the label is 0
(`cutoff`) with `exit_ts` = 15:50 ET. Exits are judged on the bid because a taker exit sells into the bid.

The stored row also records `entry_sz` (size at the ask), `target_px`, `stop_px`, `exit_ts`, `exit_reason`
and `book_age_s` = $(t - \texttt{ts\_book})$ in seconds, measured from the decision time $t$, not from $t_f$.
The replay for labels loads partitions from the previous trading day through the day (`replay_days`).

```mermaid
flowchart TD
    T0["Grid time t, 09:30 to 15:30 ET, outcome yes or no"] --> T1["Book of the outcome at t + 500 ms"]
    T1 --> T2{"Book with a best ask?"}
    T2 -- no --> T3["No label row"]
    T2 -- yes --> T4["Entry e = best ask, target = lowest tick P with P - fee(P) at least e + fee(e) + 0.01, stop = e - 0.06"]
    T4 --> T5["Next book update before 15:50 ET"]
    T5 --> T6{"Best bid at or below stop?"}
    T6 -- yes --> T7["label 0, exit_reason stop"]
    T6 -- no --> T8{"Best bid at or above target?"}
    T8 -- yes --> T9["label 1, exit_reason take_profit"]
    T8 -- no --> T10{"More updates before 15:50 ET?"}
    T10 -- yes --> T5
    T10 -- no --> T11["label 0, exit_reason cutoff"]
```

### 3.7 Maker label: resting bid with a queue model

`label_day_maker` (`src/pmedge/labels/maker.py`) answers: *if a 1-share bid is posted at the best bid now
and it fills, does a resting exit one cent higher fill before the stop, by 15:50 ET?* It replays one day's
book updates and Polymarket trades (`pm_trades`) through the queue simulator `QueueSim`
(`src/pmedge/backtest/queue.py`, Section 6 Execution simulation).

**Probe.** At $t + 500$ ms, for each outcome, a 1-share bid is placed at the best bid $e$ of the current book,
at the back of the queue: `queue_ahead` = shares already resting at $e$. If the book has no bid, no probe is
created. The bid rests at $e$ without repricing until it fills or until the first event after
`last_entry` + 500 ms, when all unfilled probes are cancelled.

**Fill rules** (from `QueueSim`): trades at our price consume `queue_ahead` first and then fill us (partial
fills possible); a trade through our price, or the opposite best quote reaching our price, fills us fully; size
leaving our level without a trade is a cancel, credited to our queue position either proportionally
(`cancel_credit="proportional"`, table `maker_labels`) or not at all (`"none"`, table `maker_labels_none`).
Trades in either token are mapped to the other as $1 - q$. At equal timestamps the order is: probe placement,
then trades, then book updates.

**Exit barriers after a fill at $e$:**

| Barrier | Rule | Label |
|---|---|---|
| Take profit | Resting 1-share ask at $T(e) = \lceil (e + \pi)/\text{tick} \rceil \cdot \text{tick}$ (maker exit, no fee), placed at the back of its queue at the fill time; filled by the same queue rules | 1 (`take_profit`) |
| Stop | On any book update of the outcome with best bid $\le \text{round\_to\_tick}(e - 0.06)$: the exit ask is cancelled | 0 (`stop`) |
| Time | Still open at 15:50 ET | 0 (`cutoff`) |
| Never filled | Bid cancelled at last entry | `null` (`unfilled`) |

With $\pi = 0.01$ and $e$ on the tick grid, $T(e) = e + 0.01$ in both markets. The maker label table also stores
`queue_ahead`, `fill_ts`, `fill_reason` and markouts `mark_{1,5,15,60}m` = outcome mid at fill time plus
1, 5, 15, 60 minutes minus $e$; these are diagnostics only and are not model features (Section 4.5).

```mermaid
flowchart TD
    M0["Grid time t, 09:30 to 15:30 ET, outcome yes or no"] --> M1["At t + 500 ms: 1-share bid at best bid e, back of queue"]
    M1 --> M2{"Filled by queue model before last entry?"}
    M2 -- no --> M3["label null, unfilled, excluded from training"]
    M2 -- yes --> M4["Resting ask at e + 0.01, stop at e - 0.06"]
    M4 --> M5{"First event before 15:50 ET"}
    M5 -- "exit ask fills" --> M6["label 1, take_profit"]
    M5 -- "best bid at or below stop" --> M7["label 0, stop"]
    M5 -- "neither by 15:50 ET" --> M8["label 0, cutoff"]
```

### 3.8 Label base rates

Label base rates set the class balance the classifiers face. December market, all 170 days, 61,370 rows per
outcome (170 x 361), from `reports/2026-12-07_december/taker/report.md` and
`reports/2026-12-07_december/maker/report.md`:

| Label | Outcome | Positive rate | Notes |
|---|---|---|---|
| Taker triple barrier | yes | 2.5% | stop 2.0%, cutoff 95.5% |
| Taker triple barrier | no | 0.8% | stop 3.1%, cutoff 96.1% |
| Maker, proportional credit | yes | 21.4% of fills | fill rate 23.3% |
| Maker, proportional credit | no | 19.0% of fills | fill rate 22.7% |
| Maker, no cancel credit | yes | 19.5% of fills | fill rate 22.0% |
| Maker, no cancel credit | no | 17.4% of fills | fill rate 21.1% |

Model performance on these labels is reported in Section 7 Results.

## 4. Classification models: taker and maker

The taker and maker models are the same estimator, calibration and walk-forward code
(`run_walkforward` in `src/pmedge/model/walkforward.py`) applied to different label tables. The taker model
estimates $P(\text{taker label} = 1 \mid x_t)$; the maker model estimates
$P(\text{maker label} = 1 \mid x_t, \text{probe filled})$. The regression model for midpoint moves and the
combined chooser are described in Section 5 Move model and combined chooser.

### 4.1 Estimator

One binary classifier is fit per fold and per outcome (`yes`, `no`), so each test day has two models per
window. `fit_xgb` (`src/pmedge/model/train.py`):

| Setting | Value | Source |
|---|---|---|
| Estimator | `xgboost.XGBClassifier` | `train.py` |
| Objective / eval metric | `binary:logistic` / `logloss` | `train.py` |
| Tree method | `hist` | `train.py` |
| `max_depth` | 3 | `model.xgb` in config |
| `n_estimators` | 200 | `model.xgb` |
| `learning_rate` | 0.05 | `model.xgb` |
| `subsample` | 0.8 | `model.xgb` |
| `colsample_bytree` | 0.8 | `model.xgb` |
| `min_child_weight` | 5 | `model.xgb` |
| `random_state` / `n_jobs` | 0 / 4 | `train.py` |
| Early stopping | none (fixed 200 rounds) | `train.py` |
| Class weighting | none (no `scale_pos_weight`, no sample weights) | `train.py` |
| Single-class fallback | if the training slice has one class, a `ConstantModel` returns the training mean | `train.py` |

Input matrix: the 142 features of Section 3.5 as float64, without scaling. Hyperparameters are fixed in the
config; there is no hyperparameter search inside the walk-forward.

### 4.2 Walk-forward scheme

`make_folds(days, window, mode, calib_days, test_days)` slides over the sorted list of days that have both
features and the chosen label table:

```math
\text{for } i = w + c,\ w + c + h,\ \dots:\quad
\text{train} = D[i-c-w,\ i-c),\quad
\text{calib} = D[i-c,\ i),\quad
\text{test} = D[i,\ i+h)
```

| Parameter | Config key | Value |
|---|---|---|
| Training window $w$ | `model.window_sweep` | 10, 20 and 30 trading days, each run separately (`train_window_days: 20` is only the default for single runs) |
| Window mode | `model.window_mode` | `rolling` (`expanding` would train on all days before the calibration slice) |
| Calibration days $c$ | `model.calib_days` | 2 |
| Test days $h$ | `model.test_days` | 1 |
| Step | equal to $h$ | 1 day |

With $N$ available days a window produces $N - w - 2$ test days (for the December market, $N = 170$: 158,
148 and 138 test days for $w$ = 10, 20, 30). An assertion checks that no test day is in its fold's training or
calibration set. Because every label is closed by 15:50 ET on its own day and folds are whole days, no
purge or embargo gap is needed between slices. Within a training slice, consecutive minutes have
overlapping label horizons and are not de-weighted (the purge in `docs/design.md` is implemented as
whole-day separation only).

### 4.3 Calibration

`Calibrator` (`src/pmedge/model/calibrate.py`) maps raw scores to probabilities:

- **Method:** isotonic regression (`sklearn.isotonic.IsotonicRegression`, `y_min=0`, `y_max=1`,
  `out_of_bounds="clip"`), fit on the raw model scores of the labelled rows of the 2 calibration days.
- **Fallbacks:** if the calibration slice has one class, the calibrated output is the constant base rate of
  that slice; if it is empty, the constant 0.
- **Output:** `p_raw` (XGBoost score) and `p_cal` (calibrated) for every test-day row; only `p_cal` drives
  trading.

For scale: two calibration days hold $2 \times 361 = 722$ rows per outcome for the taker model; at the
December taker base rates of 0.8% to 2.5% that is roughly 6 to 18 positive rows, so the isotonic map is
fitted on very few positives. Isotonic maps are step functions, so many test minutes share identical `p_cal`
values.

**Per-fold diagnostics** written to `folds.csv`: `n_train`, `pos_train`, `n_calib`, `pos_calib`, `n_test`,
`pos_test`, Brier score of `p_raw` and `p_cal`, Brier score of the training base rate (`brier_base`), AUC of
`p_raw`, and `max_p_cal`. Each run also writes `predictions.parquet`, `reliability.json` (10 equal-width
bins), `calibration.png`, `features.json`, and one pickle per (fold, outcome) under `models/` holding the
model, calibrator and feature list.

### 4.4 Taker model

**Target.** Taker triple-barrier label (Section 3.6), table `labels`; one model per outcome per fold.

**Features used by the taker model.** All 142 columns of Section 3.5, with no exclusions. Columns from the
label table are excluded by construction (Section 3.2):

| Included | Count | Excluded (not features) |
|---|---|---|
| Every column in the feature table, Section 3.5 | 142 | `ts`, `is_valid`, `outcome`, `label`, `entry_px`, `entry_sz`, `target_px`, `stop_px`, `exit_ts`, `exit_reason`, `book_age_s_label`, `day` |

**Training and evaluation set.** Rows of `features` with `is_valid` inner-joined with `labels` on `ts`; days
from `config.data.history_start` to `history_end` that have both tables (`scripts/run_all.py`).

**Decision rule** (`_decide` in `src/pmedge/backtest/engine.py`; full execution in Section 6 Execution
simulation). At each grid minute $t$ and outcome, using the book at $t + 500$ ms:

1. Skip if there is no prediction or no book, or if `p_cal < trading.entry_threshold` (0.60).
2. Entry price $e$ = best ask; target $P^{*}(e)$ as in Section 3.6 (skip if infinite); stop
   $S = \max(\text{round\_to\_tick}(e - 0.06), 0)$.
3. Size with fractional Kelly (`src/pmedge/backtest/sizing.py`):

```math
W = \pi = 0.01,\qquad
L = e - S + \phi(e) + \phi(S),\qquad
f^{*} = p - (1 - p)\,\frac{L}{W},\qquad
n_{\text{Kelly}} = \left\lfloor \kappa\, f^{*}\, \frac{E}{L} \right\rfloor
```

with $p$ = `p_cal`, $\kappa$ = `kelly_fraction` = 0.25, and $E$ = `bankroll` (1,000 USD) plus realised P&L to
date. Skip if $f^{*} \le 0$ or expected profit $pW - (1-p)L \le 0$ (`no_edge`).

4. Shares $= \min(n_{\text{Kelly}},\ \text{ask cap},\ 400 - \text{shares held on that side})$, where the ask cap is
   the shown best-ask size times `fill_fraction` (1.0 by default) less what earlier simulated buys consumed
   (Section 6). Skip if shares < `min_order_shares` (5).
5. Send a taker buy at $e$; the lot then carries its own target and stop.

**Effective threshold.** Kelly is positive only when $p > L/(L+W)$. With a 6-cent stop and a 1-cent target this
break-even probability is about 0.87 at $e = 0.15$ ($L \approx 0.068$) and about 0.88 at $e = 0.75$
($L \approx 0.076$), so in practice the Kelly test, not the 0.60 entry threshold, decides entry.

**Fixed-size variant.** `trading.fixed_shares` (default `null`) replaces Kelly by a fixed size whenever
`p_cal >= entry_threshold`, still capped by the ask and the position limit. It is used only by
`scripts/threshold_sweep.py`, which re-labels at targets of 1, 2 and 3 cents, runs one walk-forward with a
10-day window, and sweeps thresholds 0.05 to 0.60 at 10 and 50 shares per entry; it also reports the label
rate among the top 0.1% to 10% of test minutes ranked by `p_raw`.

```mermaid
flowchart LR
    TA["Features, 142 columns, valid rows"] --> TJ["Inner join on ts, split by outcome"]
    TB["Taker labels, triple barrier"] --> TJ
    TJ --> TF["Fold: train w days, calibrate 2 days, test 1 day, w = 10, 20, 30"]
    TF --> TX["XGBoost fit on training days"]
    TX --> TR["Raw scores on calibration days"]
    TR --> TC["Isotonic calibrator"]
    TX --> TS["Raw scores on test day"]
    TS --> TP["Calibrated probability p_cal"]
    TC --> TP
    TP --> TDEC{"p_cal at least 0.60?"}
    TDEC -- no --> TK0["Skip minute"]
    TDEC -- yes --> TK["Fractional Kelly 0.25, skip if no edge"]
    TK --> TQ["Caps: ask size, 400 per side, minimum 5 shares"]
    TQ --> TO["Taker buy at best ask at t + 500 ms, with target and stop"]
```

### 4.5 Maker model

**Target.** Maker label (Section 3.7), table `maker_labels` (proportional cancel credit) or
`maker_labels_none` (no cancel credit); `scripts/run_maker.py` runs both. Rows whose probe never filled carry a
`null` label: they are excluded from training, calibration and scoring, but the model still predicts them on
test days so that the backtest has a probability for every minute. The model is therefore
$P(\text{win} \mid \text{filled}, x_t)$; it does not model the probability of being filled.

**Features used by the maker model.** The same 142 columns as the taker model (Section 3.5), with the same
exclusions. There are **no maker-specific features**: `queue_ahead`, `fill_ts`, `fill_reason` and the markouts
exist in the maker label table, but `load_dataset` reads only `ts`, `outcome` and `label` from it (the maker
table has no `book_age_s`, so `book_age_s_label` is the constant 0 and excluded). Queue state therefore enters
the model only indirectly, through the book features (`pm_yes_bid_sz`, `pm_no_bid_sz`, `pm_yes_depth_bid_5c`,
`pm_yes_imbalance`, `pm_n_updates_today`).

| Included | Count | Excluded (not features) |
|---|---|---|
| Every column in the feature table, Section 3.5 | 142 | label-table columns `entry_px`, `queue_ahead`, `filled`, `fill_ts`, `fill_reason`, `target_px`, `stop_px`, `exit_reason`, `exit_ts`, `mark_1m`, `mark_5m`, `mark_15m`, `mark_60m` (never joined); `ts`, `is_valid`, `outcome`, `label`, `book_age_s_label`, `day` |

**Training set.** Days with both `features` and the maker label table (`scripts/run_maker.py`); maker labels
need `pm_trades` for the queue model (`scripts/build_maker_labels.py`).

**Decision rule** (`run_maker_backtest`, `src/pmedge/backtest/maker_engine.py`). At each grid minute $t$ and
outcome, at $t + 500$ ms, with $e$ = current best bid and $p$ = `p_cal`:

```math
W = T(e) - e = 0.01,\qquad
L = e - S + \phi(S),\qquad S = \text{round\_to\_tick}(e - 0.06),\qquad
f^{*} = p - (1 - p)\,\frac{L}{W}
```

- No entry fee is charged in $L$ (makers pay no fee); the stop is a taker sale and pays $\phi(S)$.
- If $p <$ 0.60 (`below_threshold`) or $f^{*} \le 0$ (`no_edge`): cancel any working bid.
- If a working bid already sits at $e$: keep it (it keeps its queue place).
- Otherwise: shares $= \min(\lfloor 0.25\, f^{*} E / L \rfloor,\ \lfloor 400 - \text{held} \rfloor)$; if at least 5,
  cancel the old bid and post a new one at $e$ at the back of the queue (`bid` or `reprice`), else
  `min_order`. There is no ask-size cap, because the order rests on the bid.
- All bids are cancelled at 15:30 ET. Each filled piece gets a resting ask at $e + 0.01$ and a taker stop at
  $S$; at 15:50 ET remaining asks are cancelled and the closing exit runs (Section 6).

The break-even probability $L/(L+W)$ is about 0.86 at $e = 0.15$ and about 0.87 at $e = 0.75$
(`scripts/run_maker.py` prints the same "about 87%" figure at a 0.75 entry), so, as for the taker, the Kelly test
binds before the 0.60 threshold.

```mermaid
flowchart LR
    MA["Features, 142 columns, valid rows"] --> MJ["Inner join on ts, split by outcome"]
    MB["Maker labels, 1-share probe via queue model"] --> MJ
    MJ --> MN["Drop unfilled probes for fitting, keep them for prediction"]
    MN --> MF["Fold: train w days, calibrate 2 days, test 1 day, w = 10, 20, 30"]
    MF --> MX["XGBoost fit on filled training rows"]
    MX --> MR["Raw scores on filled calibration rows"]
    MR --> MC["Isotonic calibrator"]
    MX --> MS["Raw scores on every test-day row"]
    MS --> MP["p_cal = P of win given fill"]
    MC --> MP
    MP --> MD{"p_cal at least 0.60 and Kelly positive?"}
    MD -- no --> MK0["Cancel working bid"]
    MD -- yes --> MH{"Working bid already at best bid?"}
    MH -- yes --> MK1["Keep bid and queue place"]
    MH -- no --> MK["Fractional Kelly 0.25, cap 400 per side, minimum 5 shares"]
    MK --> MO["Post bid at best bid, back of queue, exit ask at e + 0.01, stop at e - 0.06"]
```

### 4.6 Summary of the two classifiers

| | Taker model | Maker model |
|---|---|---|
| Question | Does buying at the ask now reach the bid target net of fees before the stop? | Given that a bid at the best bid fills, does an ask 1 cent higher fill before the stop? |
| Label table | `labels` | `maker_labels`, `maker_labels_none` |
| Rows used for fitting | all labelled minutes with a book and an ask at $t$ + 500 ms | filled probes only |
| Features | 142 (Section 3.5) | the same 142 |
| Estimator | XGBoost, depth 3, 200 trees, learning rate 0.05 | identical |
| Calibration | isotonic on 2 days | identical |
| Walk-forward | rolling 10 / 20 / 30 days, 2 calibration days, 1 test day | identical |
| Entry | `p_cal` at least 0.60 and Kelly positive; taker buy at the ask | `p_cal` at least 0.60 and Kelly positive; resting bid at the best bid |
| Kelly win / loss | $W = 0.01$; $L = e - S + \phi(e) + \phi(S)$ | $W = 0.01$; $L = e - S + \phi(S)$ |
| Caps | Kelly 0.25, ask size x fill fraction, 400 per side, minimum 5 | Kelly 0.25, 400 per side, minimum 5 |
| Exit | bid reaches target (taker sale), stop, or 15:50 ET close | resting ask fills (maker), stop, or 15:50 ET close |
| Entry script | `scripts/run_all.py` | `scripts/run_maker.py` |

## 5. Move regression model and combined chooser

Sections 3 and 4 describe two classifiers that answer "does a trade placed now reach a fixed profit target
before its stop?". This section covers two further strategies built on the same feature table: a regression
that predicts the size and sign of the Yes midpoint move directly (Section 5.1), and a rule that each minute
picks between the taker and maker classifiers (Section 5.2). The execution machinery both rely on is in
Section 6; results are in Sections 7 and 8.

### 5.1 Move regression model

Code: `src/pmedge/labels/move.py`, `src/pmedge/model/regression.py`, `src/pmedge/backtest/move_engine.py`,
driven by `scripts/run_move.py`. Reports: `reports/2026-12-06_move_run/` (June) and
`reports/2026-12-07_december/move/` (December).

#### 5.1.1 Target

For each decision-grid time `t` from session start to last entry (09:30 to 15:30 ET, every
`grid.snapshot_interval_s` = 60 s, the same grid as the taker labels) and each horizon `h` in
`HORIZONS = (15, 30, 60)` minutes:

```
mid(t)      = (best_bid + best_ask) / 2 of the Yes book in force at t (ts_recv <= t)
move_<h>m   = mid(min(t + h, exit_time)) - mid(t)          [dollars per share]
```

- A missing best bid counts as 0 and a missing best ask as 1, as in the feature builder.
- **Clipping of the horizon:** the end point is capped at the closing exit time (15:50 ET, or 12:50 on early-close
  days), so labels never cross into the next session. Late-session labels therefore cover less than `h` minutes.
- Rows with no Yes book at `t` (NaN midpoint) are dropped.
- The No midpoint is `1 - Yes midpoint`, so one target serves both sides: a predicted down move is a predicted
  No move of the same size.
- **Clipping of the target (optional):** `run_regression_walkforward(..., clip=c)` (`scripts/run_move.py --clip`)
  winsorizes the training targets at `+-c`. Scoring and backtests always use the true move. The default runs are
  unclipped; `reports/2026-12-06_move_run/report_clip2c.md` is the June run with `--clip 0.02`.

Labels are written to the `move_labels` table (`ts`, `mid`, `move_15m`, `move_30m`, `move_60m`).

#### 5.1.2 Features used by the move model

The model uses the same feature table as the taker and maker classifiers. `load_move_dataset` keeps
`is_valid` rows, inner-joins them with the labels on `ts`, and `feature_columns` (`src/pmedge/model/train.py`)
selects every numeric column except `ts`, `is_valid`, `label`, and the move-specific `label_mid` and `day`.
This gives the same 142 columns as the classifiers (checked against the stored feature files of both markets).
Definitions are in Section 3.

| Group | Name pattern | Expansion | Count |
|---|---|---|---|
| Stock log returns | `ret_<h>_<SYM>` | `<h>` in {`1m`, `5m`, `30m`, `open`, `prevclose`} x 18 symbols (NVDA, SOXX, TSM, ASML, AVGO, ANET, SMCI, ANT, MSFT, GOOGL, AMZN, META, ORCL, AMD, MU, SMH, QQQ, SPY) | 90 |
| Named-stock basket | `basket_ret_<h>` | equal-weight mean over the 7 `named_stocks` that have data, 5 horizons | 5 |
| Semis vs Nasdaq | `soxx_qqq_ret_<h>` | SOXX return minus QQQ return, 5 horizons | 5 |
| Distance to threshold | `thr_dist_<SYM>` | log(price / (ATH close x (1 - drop))) for the 7 threshold symbols (NVDA, SOXX, TSM, ASML, AVGO, ANET, SMCI) | 7 |
| Vol-scaled distance | `thr_dist_vol_<SYM>` | `thr_dist` divided by 30-day daily close-to-close vol, same 7 symbols | 7 |
| Near-threshold count | `thr_n_within_5pct` | number of threshold symbols within 5% of their threshold price | 1 |
| Anthropic (ANT) | `ant_drop_ath_close`, `ant_drop_intraday_max`, `has_ant` | drop from ATH close, drop from intraday max, data-present flag | 3 |
| Realised volatility | `rvol_<w>_<SYM>` | `<w>` in {`5m`, `30m`} x {NVDA, SOXX}, root sum of squared 1-minute log returns | 4 |
| Polymarket book | `pm_yes_bid`, `pm_yes_ask`, `pm_yes_mid`, `pm_yes_spread`, `pm_yes_bid_sz`, `pm_yes_ask_sz`, `pm_no_bid`, `pm_no_ask`, `pm_no_bid_sz`, `pm_no_ask_sz`, `pm_yes_imbalance`, `pm_yes_depth_bid_5c`, `pm_yes_depth_ask_5c`, `pm_book_age_s`, `pm_yes_mid_chg_prev`, `pm_yes_mid_chg_open`, `pm_n_updates_today` | listed individually | 17 |
| Time | `minutes_since_open`, `minutes_to_close`, `day_of_week` | listed individually | 3 |
| **Total** | | | **142** |

Differences from the taker and maker feature sets:

- **None in the columns.** The same 142 inputs feed all three models.
- **Row structure.** The classifiers train one model per outcome (Yes, No) on `(ts, outcome)` rows; the move model
  trains one model per horizon on one row per `ts` and gets the No side from the sign of the prediction.
- **Rows kept.** The maker classifier drops rows whose 1-share probe never filled (null label). The move model has
  no null labels, so it keeps every valid minute.

#### 5.1.3 Estimator and hyperparameters

`fit_regressor` fits `xgboost.XGBRegressor` with `tree_method="hist"`, `random_state=0`, `n_jobs=4` and the shared
`model.xgb` block of the config:

| Hyperparameter | Value | Source |
|---|---|---|
| `objective` | `reg:squarederror` | `scripts/run_move.py --objective` (default) |
| `max_depth` | 3 | `model.xgb` |
| `n_estimators` | 200 | `model.xgb` |
| `learning_rate` | 0.05 | `model.xgb` |
| `subsample` | 0.8 | `model.xgb` |
| `colsample_bytree` | 0.8 | `model.xgb` |
| `min_child_weight` | 5 | `model.xgb` |
| target clip | none (0.02 in the clip run) | `--clip` |

The values are the same in both market configs. No hyperparameter search was run.

#### 5.1.4 Walk-forward fitting

The move model uses the classifiers' fold generator (`make_folds`, `src/pmedge/model/walkforward.py`). Over the
ordered list of trading days with features:

- **Train:** the `window` days before the calibration slice (rolling; `model.window_mode: rolling`).
- **Calibrate:** the next `model.calib_days` = 2 days.
- **Test:** the next `model.test_days` = 1 day.
- Folds then step forward one test day.

`scripts/run_move.py` runs every pair of horizon in {15, 30, 60} and window in {10, 20, 30}, giving nine
walk-forward runs per market. The first test day is day `window + 2` of the sample. That gives 27 / 17 / 7 test days
on the June market's 39 days, and 158 / 148 / 138 on the December market's 170 days. All test days are whole
trading days outside their own training and calibration slices.

#### 5.1.5 Calibration: raw vs calibrated predictions

A tree ensemble fitted to a noisy target that is mostly zero tends to over- or under-state move sizes. Each fold
therefore fits a linear rescale on the calibration days (`linear_calibration`):

```
label = a + b * raw          (ordinary least squares on the 2 calibration days)
b     = clip(b, 0, 1.5)
pred_cal = a + b * pred_raw  (applied to the test day)
```

If there are fewer than 10 calibration rows, or the raw predictions are constant, the fold falls back to the
identity (`a = 0`, `b = 1`). Both `pred_raw` and `pred_cal` are saved (`predictions_h<h>_w<w>.parquet`), scored
and backtested separately. In practice the slope is usually at or near its lower bound. In the stored fold tables
the median `b` is 0.00 on the June market (`reports/2026-12-06_move_run/folds.csv`, 60% of folds at exactly 0) and
0.03 on the December market (38% at 0). `pred_cal` is therefore mostly the calibration-day intercept and rarely
clears the trading cost (Section 8).

Out-of-sample fit statistics (`fit_stats`) are reported for each horizon, window and prediction column: Pearson
and Spearman correlation, the usual R² (around the test mean), **R² vs zero** = `1 - SSE / sum(y^2)` (skill
over predicting no move, the relevant baseline for a trader), sign hit rate over minutes with a nonzero move, and
the mean of per-day correlations.

#### 5.1.6 Decision rule

`run_move_day` (`src/pmedge/backtest/move_engine.py`) acts at each grid time `t` from 09:30 to 15:30 ET, at
`t + latency_ms` (500 ms), using the book then in force for each outcome `o`:

```
g_yes = pred           g_no = -pred                     (expected gain per share)
c_o   = (best_ask_o - best_bid_o) + fee(best_ask_o) + fee(best_bid_o)   (round-trip cost per share)
edge_o = g_o - c_o
choose the outcome with the larger edge; buy it only if edge > margin
```

- `fee(p) = 0.04 * p * (1 - p)` (Section 6.4).
- Buying at the ask and selling at the bid `h` minutes later earns `(mid' - mid) - spread/2 - spread'/2 - fees`.
  The rule uses today's spread for both halves.
- `margin` is the extra edge per share required beyond cost. `scripts/run_move.py` runs margins 0 and 0.01 (1¢).
- At most one side and one lot per minute. Lots stack across minutes.
- Decisions with no prediction or no two-sided book are logged and skipped.
- The move model does not use `entry_threshold`, `kelly_fraction` or `profit_per_share`.

#### 5.1.7 Sizing and exits

- **Size:** a fixed `MoveRule.shares` = 50 shares per entry (`--shares`). The size is capped by the shares available
  at the best ask (`fill_fraction` applied, own earlier fills removed) and by room under `max_position_per_side`
  (400). Entries below `min_order_shares` (5) are skipped.
- **Horizon exit:** the lot is sold into the bids, walking levels, at the book in force at `fill_ts + h` (fill time
  plus the horizon). If the bids are too thin, the unsold part stays open, is retried on each later book update,
  and is finally closed at the closing exit.
- **Stop:** `stop_px = to_tick(entry_px - stop_distance)` with `stop_distance` = 6¢. It is checked on every book
  update via the shared `check_lot_exits`. Take-profit is disabled (`target_px = inf`).
- **Closing exit:** at 15:50 ET the shared merge-vs-sell exit (Section 6.7.4) closes whatever is left.
- **Ordering at equal timestamps:** book updates (stop checks), then horizon exits, then entries, then the
  closing exit.

#### 5.1.8 Perfect-foresight bound

For every horizon, window and margin, `scripts/run_move.py` also runs the backtest with `col="label"`, i.e. the
prediction equals the realised move. This gives an upper bound on the rule. It is not a guaranteed profit: the
label is measured from the book at `t` to `min(t + h, exit_time)`, while the trade enters at `t + 500 ms` and exits
at `t + 500 ms + h` after paying the spread and fees on both legs.

#### 5.1.9 Training and inference flow

```mermaid
flowchart TD
    A["pm_book_events, pmdata books"] --> B["BookReplay.at t, Yes book"]
    B --> C["labels/move.py: mid at t and at min of t+h and exit_time"]
    C --> D["move_labels: move_15m, move_30m, move_60m"]
    F["features table, is_valid rows, 142 columns"] --> J["inner join on ts"]
    D --> J
    J --> K["make_folds: W train days, 2 calibration days, 1 test day, rolling"]
    K --> L["XGBRegressor on train days, optional target clip"]
    L --> M["predict calibration days"]
    M --> N["OLS label = a + b * raw, b clipped to 0..1.5"]
    L --> O["predict test day: pred_raw"]
    O --> P["pred_cal = a + b * pred_raw"]
    N --> P
    O --> Q["move_engine at t + 500 ms: edge = gain - round-trip cost, per side"]
    P --> Q
    D -->|"oracle: pred = realised move"| Q
    Q --> R{"larger edge exceeds margin?"}
    R -->|"no"| S["skip minute"]
    R -->|"yes"| T["buy up to 50 shares at best ask"]
    T --> U["exit: horizon sale into bids, 6c stop, or 15:50 closing exit"]
    U --> V["trade_log, equity_daily, fit statistics, report.md"]
```

### 5.2 Combined taker/maker chooser

Code: `run_maker_day(..., taker_preds=...)` in `src/pmedge/backtest/maker_engine.py`, driven by
`scripts/run_combined.py`. Reports: `reports/2026-12-06_combined_run/` (June) and
`reports/2026-12-07_december/combined/` (December).

The chooser has no learned parameters of its own. Each minute and each outcome it takes the calibrated
probabilities of the taker classifier (`P(win)` when buying at the ask now) and the maker classifier
(`P(win | our bid at the best bid fills)`). It turns each into a fractional-Kelly fraction under that
strategy's own payoff, and executes the one with the larger Kelly fraction.

#### 5.2.1 Comparing the two edges

At decision time `t`, acted on at `t + 500 ms`, for outcome `o`:

1. **Maker Kelly fraction.**
   - `e` = current best bid.
   - `stop = to_tick(e - stop_distance)`.
   - Win `W_m = maker_target(e, profit_per_share, tick) - e`, where the resting sell is at entry plus the target,
     rounded up to the tick, and pays no fee.
   - Loss `L_m = e - stop + fee(stop)` (taker stop, one fee).
   - `f_maker = p_m - (1 - p_m) * L_m / W_m` if the maker probability `p_m >= entry_threshold` (0.60), otherwise -1.
     If the maker model has no prediction for the minute, `f_maker = -1`.
2. **Taker Kelly fraction.**
   - The taker lot is evaluated with the taker engine's rules (`size_lot`, `src/pmedge/backtest/sizing.py`).
   - Entry at the best ask; `target = target_bid(ask, profit_per_share)`, clearing both taker fees plus the target.
   - Win `W_t = profit_per_share`. Loss `L_t = ask - stop + fee(ask) + fee(stop)`.
   - The taker leg is **tradable** only if all of these hold: `p_t >= entry_threshold`, an ask exists, the target
     is finite, Kelly is positive with positive expected value, and the Kelly size (after the ask-size and position
     caps) is at least `min_order_shares`.
3. **Choice.** If the taker leg is tradable and `f_taker > f_maker`, the engine cancels any resting bid on that
   outcome and buys at the ask. Otherwise the maker logic runs:
   - Cancel the bid if `p_m` is below the threshold or the maker Kelly fraction is not positive.
   - Keep the bid if it already rests at the current best bid; it keeps its queue place.
   - Otherwise cancel and rebid at the best bid, at the back of the queue.

**Tie-breaking.** The comparison is strict (`sz.f_star <= f_maker` rejects the taker leg), so an exact tie goes to
the maker path. When the maker model has no prediction, any tradable taker leg wins. The maker side counts as a
contender once `p_m >= entry_threshold`. The engine does not first check whether its Kelly size would clear
`min_order_shares`; that check happens only later in the maker path.

#### 5.2.2 Sizing, exits and shared state

- **Taker leg:** fractional Kelly via `size_lot`: `floor(0.25 * f_taker * equity / L_t)`. It is capped by the
  shares at the best ask and by `max_position_per_side - held - shares on the resting bid`, and skipped below 5
  shares.
- **Maker leg:** `floor(0.25 * f_maker * equity / L_m)`, capped by the same position room (the current bid's own
  shares are added back when repricing), and skipped below 5 shares.
- **Exits:**
  - Taker lots exit when the bid reaches their `target_bid` (checked on book updates, selling into the bids).
  - Maker lots exit through their resting ask (queue model, no fee).
  - Both share the 6¢ taker stop and the closing exit.
- **Shared state:** both legs use one `Portfolio`, so equity, the 400-share per-side limit and the closing
  merge-vs-sell decision cover taker and maker lots together.

#### 5.2.3 Profit targets

`scripts/run_combined.py --targets` defaults to 0.0025, 0.005 and 0.01 (0.25¢, 0.5¢, 1¢ per share after fees).
For each target:

- **Taker labels** are rebuilt at that target into `labels_t25`, `labels_t50`, `labels_t100` (target in hundredths
  of a cent). A separate taker walk-forward is run on each.
- **Maker labels** are not rebuilt. Both cancel rules use the stored `maker_labels` / `maker_labels_none`, built at
  the config target of 1¢. One maker walk-forward serves all targets.
- **Maker exit price** in the backtest is `maker_target(entry, target, tick)`:
  - On the June market (1¢ tick) a resting sell cannot sit less than one tick above entry, so every target up to 1¢
    gives the same 1¢ maker exit, and only the taker side changes with the target.
  - On the December market (0.1¢ tick) the maker exit follows the target (for example entry 0.500 with a 0.25¢
    target rests at 0.503). The maker model is still trained on 1¢ labels.
- **Common settings:** a 10-day rolling window (`--window`) and the proportional cancel rule (`--credit`). Taker
  predictions are restricted to the maker walk-forward's test days, so all three strategies run on the same days.
- **Runs per target:** taker only (`run_backtest`), maker only, and combined, each with the model and with perfect
  foresight (`p = label`, nulls as 0, resting bids held while the best bid stays put).

#### 5.2.4 Feature inputs

| Input to the chooser | Produced by | Features behind it | Labels behind it | Calibration |
|---|---|---|---|---|
| Taker `p_cal`, per outcome | `run_walkforward` on `labels_t<target>` | the 142 columns of Section 5.1.2 | triple-barrier at the target, 6¢ stop | isotonic, 2 calibration days |
| Maker `p_cal`, per outcome | `run_walkforward` on `maker_labels` (or `_none`) | the same 142 columns | 1-share probe at the best bid, 1¢ exit, 6¢ stop; unfilled probes excluded | isotonic, 2 calibration days |
| Book state at `t + 500 ms` | `BookReplay`, `QueueSim` | none (execution input) | none | none |
| Equity, open lots, resting orders | `Portfolio`, `QueueSim` | none (execution input) | none | none |

#### 5.2.5 Decision flow

```mermaid
flowchart TD
    A["minute t, outcome o, acted at t + 500 ms"] --> B{"maker p_cal present?"}
    B -->|"no"| C["f_maker = -1"]
    B -->|"yes"| D["maker Kelly: W = maker_target - e, L = e - stop + fee at stop"]
    D --> E{"maker p at least entry_threshold?"}
    E -->|"yes"| F["f_maker = maker Kelly fraction"]
    E -->|"no"| C
    C --> G{"taker leg tradable? p at least 0.60, ask, finite target, Kelly size at least 5"}
    F --> G
    G -->|"no"| H["maker path"]
    G -->|"yes"| I{"taker Kelly fraction strictly above f_maker?"}
    I -->|"no, ties go to maker"| H
    I -->|"yes"| J["cancel resting bid, buy at best ask as taker lot"]
    H --> K{"maker p present, at least threshold, Kelly positive?"}
    K -->|"no"| L["cancel resting bid"]
    K -->|"yes"| M{"resting bid already at best bid?"}
    M -->|"yes"| N["keep bid and its queue place"]
    M -->|"no"| O{"Kelly shares within position room at least 5?"}
    O -->|"no"| L
    O -->|"yes"| P["cancel and rebid at best bid, back of queue"]
    J --> Q["exits: bid reaches target_bid, 6c stop, closing exit"]
    P --> R["on fill: resting ask at maker_target, 6c stop, closing exit"]
    N --> R
```

---

## 6. Execution simulation and backtest engines

Three event-driven engines replay historical Polymarket books one trading day at a time. They share the fill
model, fee model, lot accounting and closing exit:

| Engine | File | Entry | Exit | Fills |
|---|---|---|---|---|
| Taker | `src/pmedge/backtest/engine.py` | buy at best ask when calibrated `p >= entry_threshold` and Kelly is positive | bid reaches fee-aware target, stop, closing exit | `BookLedger` |
| Maker / combined | `src/pmedge/backtest/maker_engine.py` | resting bid at best bid (maker); optional taker buy (combined) | resting ask at target (maker) or bid at target (taker lots), stop, closing exit | `QueueSim` for resting orders, `BookLedger` for taker legs, stops and closing exit |
| Move | `src/pmedge/backtest/move_engine.py` | buy at best ask when predicted move minus round-trip cost exceeds margin | horizon, stop, closing exit | `BookLedger` |

### 6.1 Common conventions

- **Book.** `BookReplay` rebuilds each outcome's book from snapshots and changes and keeps the top 20 levels per
  side. `BookReplay.at(ts)` returns the latest state with `ts_recv <= ts`. The engines load the book partitions
  from the previous trading day through the current day (`load_replay`, `src/pmedge/labels/triple_barrier.py`), so
  the book in force at 09:30 is usually the last book of the prior session. This is the same loader the labels
  use, so entry books match label books.
- **Decision grid.** Every `grid.snapshot_interval_s` = 60 s from `session_start` (09:30 ET) to `last_entry`
  (15:30 ET).
- **Latency.** A decision made at grid time `t` executes at `t + latency_ms` (500 ms) against
  `BookReplay.at(t + latency)`. Book age for reporting is measured from `t` (`t - ts_book`). Exits have no added
  latency: they execute on the book update that triggers them, or on the book in force at the scheduled exit time.
- **Event order within a day.** All events are sorted by time.
  - Taker engine: at equal timestamps, book updates (exit checks) run before entries, and the closing exit runs
    last.
  - Move engine: horizon exits are inserted between book updates and entries.
  - Maker engine: decisions run before same-timestamp tape events (trades, then book updates).
- **No overnight risk.** Every position is closed at `exit_time` (15:50 ET).
- **Equity.** `Portfolio.equity = bankroll + realised P&L`, carried across the days of one backtest. Kelly sizing
  therefore compounds.
- **Market impact.** Hypothetical orders never change the real book or the real trades. The only impact modelled
  is that the backtest's own taker fills deplete the levels they hit until that outcome's book next updates.

### 6.2 Taker fill model

`BookLedger` (`src/pmedge/backtest/fills.py`) tracks, for each outcome, the shares consumed from the current book
state (keyed by `ts_book`). It resets when a newer book arrives.

- **Buys: one level only.** A taker buy fills only at the best ask; it does not walk the ask book. The shares
  available are:

  ```
  available = min( floor(shown_size_at_best_ask * fill_fraction) - already_bought_there_from_this_book_state,
                   floor(size_left_at_that_level) )
  ```

  Repeated buys on an unchanged book therefore never exceed `fill_fraction` of the displayed size in total.
  `fill_fraction` defaults to 1.0. `scripts/run_all.py` also runs 0.5 and 0.25 as a sensitivity check.
- **Sells: walk the bids.** Exits sell level by level at each level's own price, with the taker fee charged per
  level. Consumed bid size is also removed until the next update. Gap fills below the stop are therefore real
  fills, and a large take-profit can average below the target.
- **Partial exits.** Stops, take-profits and horizon exits use `allow_partial=True`: if the visible bids run out,
  the unsold remainder stays open. The closing exit's remainder sale raises `NoBidError` if the bids cannot absorb
  it (the design assumes a bid always exists at 15:50).

### 6.3 Maker queue model

`QueueSim` (`src/pmedge/backtest/queue.py`) decides when a hypothetical resting limit order fills. It is used by
the maker labels (`src/pmedge/labels/maker.py`) and by the maker and combined backtests.

**Inputs (`Tape`).**
- Book updates of both outcomes, and Polymarket Data API trades (whole-second `ts_exch` timestamps), merged in
  time order from 60 s before the open to the closing exit.
- Each trade is applied to both tokens: a Yes trade at `q` is also a No trade at `1 - q` for the same size.
- At equal timestamps trades come before book updates. A trade is therefore applied at the start of its second,
  against the book as it stood then.

**Placement.** An order joins the back of the queue at its price. `ahead` is set to the displayed size at that
price in the latest book. Repricing is a cancel followed by a new order at the back of the new queue.

**Trades advance the queue.** A trade is assigned to the bid side if `q <= best_bid` and to the ask side if
`q >= best_ask`. If the trade is inside the spread or the side is ambiguous, it goes to the nearer side. Then, for
each of our orders on that side:

| Trade relative to our price | Effect |
|---|---|
| At our price | First consumes any "drop credits" (below), then `ahead`; whatever volume remains fills us (partial fills allowed) |
| Through our price (below our bid, above our ask) | Our whole level traded: we fill in full (`trade_through`) |

**Book updates.**
- **Crossed:** if the opposite best price reaches our price (best ask at or below our bid, or best bid at or above
  our ask), the order fills in full (`crossed`).
- **Otherwise:** the size that left our level without a matching trade is treated as a cancel:

  ```
  drop = last_level_size - new_level_size - trade_volume_already_applied_at_this_level
  ```

**Cancel rules (best and worst case).** The data cannot say where in the queue a cancelled order sat, so two
rules bracket the outcome:

| `cancel_credit` | Rule | Interpretation |
|---|---|---|
| `proportional` (default) | `ahead -= drop * min(1, ahead / last_level_size)` | cancels are spread evenly through the queue, so we move up by our share of each cancel |
| `none` | `ahead` is not reduced by cancels | worst case: only trades move us up |

Under both rules `ahead` is then capped at the new level size: we cannot have more shares ahead than the level
holds. Under `none` a shrinking level can therefore still move the order up. If our price is beyond the 20
displayed levels, the update carries no information and is ignored.

**Double-count fix.** Data API trade timestamps can trail the book change they caused by a few seconds, so one
trade can appear twice: once as a level drop and once as a trade print. The simulator handles both orders of
arrival:

1. **Trade first, then book.** Volume already applied at our price (`traded_since`) is subtracted from the next
   observed drop, so it is not also counted as a cancel.
2. **Book first, then trade.** When an unexplained drop moves us up (through cancel credit or the level-size cap),
   the amount is stored as a time-stamped credit. A trade at our price within `trade_lag_s` = 5 s uses up those
   credits before it reduces `ahead` or fills us.

**Own orders.** Several of our orders at one price are processed in placement order. Each order's `ahead` counts
only the real displayed size, and each order is matched against the full trade size, so our own orders do not
queue behind one another. In the maker engine this matters only when several exit asks rest at the same price.

**Validation.** `scripts/check_queue_live.py` tests the model's assumptions on live recordings (no orders are
placed):
- trade-to-book lag at the best levels;
- the trade vs cancel split, which is the gap between the two cancel rules;
- probe fill rates using millisecond live trades vs whole-second Data API trades.

### 6.4 Fee model

`src/pmedge/fees.py`, Polymarket Tech-market taker fee:

```
taker_fee(shares, p) = shares * fee_rate * p * (1 - p)        fee_rate = 0.04 (trading.fee_rate)
```

- **Size of the fee:** at most 1¢ per share at `p = 0.50`, and 0.51¢ at `p = 0.15` or `0.85`.
- **Who pays:** taker buys, taker sells (per level walked) and stops pay the fee. Maker fills (resting bids and
  resting asks) and merges pay nothing. No maker rebate is credited, which is conservative.
- **`target_bid(entry, profit)`:** the lowest bid on the tick grid at which `bid - fee(bid) >=
  entry + fee(entry) + profit`. This is the price where selling clears both fees plus the target. Example: entry
  0.50 with a 1¢ target on a 1¢ tick gives a target bid of 0.53.
- **`maker_target(entry, profit, tick)`:** `entry + profit`, rounded up to the tick. It is at least one tick above
  entry.
- **Tick sizes:** `to_tick` rounds stops and targets to `market.tick_size` (0.01 June, 0.001 December).

### 6.5 Sizing

| Engine | Rule (`src/pmedge/backtest/sizing.py` unless noted) | Caps |
|---|---|---|
| Taker | `W = profit_per_share`; `L = entry - stop + fee(entry) + fee(stop)`; `f* = p - (1 - p) L / W`; shares `= floor(kelly_fraction * f* * equity / L)`; skip if `f* <= 0` or `p W - (1 - p) L <= 0` | best-ask available shares, `max_position_per_side - held`, skip below `min_order_shares` |
| Taker, `fixed_shares` set | `min(fixed_shares, ask cap, room)` whenever `p >= entry_threshold`, ignoring the Kelly edge test (`scripts/threshold_sweep.py` only) | same |
| Maker (`maker_engine.py`) | `W = maker_target - e`; `L = e - stop + fee(stop)`; same Kelly formula | `max_position_per_side - held - shares already bid`, `min_order_shares` |
| Move (`move_engine.py`) | fixed `MoveRule.shares` (50) | best-ask available shares, room, `min_order_shares` |

### 6.6 Position and lot accounting

`src/pmedge/backtest/lots.py`:

- **Lots.** Each fill opens a `Lot` with:
  - `entry_ts` (decision time `t`) and `fill_ts` (`t + latency`, or the queue fill time for maker lots);
  - `entry_px`, `shares`, `entry_fee_ps`;
  - `target_px`, `stop_px`;
  - the entry book age;
  - the signal (`p_cal`, or the predicted move in the move engine).
- **Exit checks.** A lot is checked only against book updates strictly after its `fill_ts`.
- **Closes.** Every full or partial close writes one `TRADE_LOG` row: shares closed, pro-rata entry fee, exit
  price (volume-weighted over the levels walked), exit fee, `exit_reason` and P&L:

  ```
  pnl = gross_exit_proceeds - shares * entry_px - pro_rata_entry_fee - exit_fee
  ```

  A lot closed in pieces gives several rows with the same `lot_id`. `exit_reason` is one of `take_profit`, `stop`,
  `horizon`, `eod_merge` or `eod_sell`.
- **Merges.** A Yes/No pair redeems for $1.00 with no fee. Each leg is credited $0.50 per share, so the two legs'
  P&L sum to `1.00 - both entry prices - both entry fees`.
- **Daily summary.** `EQUITY_DAILY` holds one row per day: P&L, end-of-day equity, exposure and number of lots.
  `report/metrics.py` aggregates trade-log rows into lots before computing hit rate, win rate and the other
  metrics (Section 7).

### 6.7 Exits

#### 6.7.1 Taker lots (`check_lot_exits`, `src/pmedge/backtest/exit.py`)

On every new book of the lot's outcome, lots are checked oldest first against the effective best bid (the real bid
less what earlier exits in the same book state consumed):

- **Take-profit** if `best_bid >= target_px` (`target_bid`, fee-aware).
- **Stop** if `best_bid <= stop_px`, where `stop_px = max(to_tick(entry - stop_distance), 0)` with `stop_distance`
  = 6¢.

Either exit sells the lot walking the bids.

#### 6.7.2 Maker lots (`maker_engine.py`)

- **Entry fill:** each filled piece of a bid (partial fills allowed) becomes a lot with zero entry fee.
- **Take-profit:** a resting ask is placed at `maker_target(entry)`, at the back of that queue. Its fills close
  the lot as `take_profit` with zero fee.
- **Stop:** when the best bid reaches `to_tick(entry - stop_distance)`, the ask is cancelled and the lot is sold
  as a taker, walking the bids.
- **Bid cancellation:** all resting bids are cancelled after `last_entry + latency`.
- **Oracle runs only** (`hold_bids=True`): a bid is kept while the best bid stays at its price, even if the
  signal drops.

#### 6.7.3 Move lots

The move engine uses a horizon exit at `fill_ts + h`, the shared stop with take-profit disabled, and the closing
exit (Section 5.1.7).

#### 6.7.4 Closing exit (`eod_exit`)

At `exit_time` (15:50 ET; 12:50 on early-close days), after all resting maker asks are cancelled:

1. `pairs = min(Yes shares held, No shares held)`, taken from each side's lots oldest first.
2. **Sell value** = proceeds from walking both bid books for `pairs` shares, minus taker fees. **Merge value** =
   $1.00 per pair.
3. Sell both legs only if both books can absorb the full pair count **and** the sell value is strictly greater
   than the merge value. Otherwise merge (a tie merges).
4. Sell any unpaired remainder into the bids, oldest lot first (`eod_sell`).
5. The engine raises an error if any position is still open after this step.

### 6.8 Capital at risk and exposure

- **Peak capital** (`capital_stats`, `src/pmedge/report/metrics.py`): the maximum, over time, of the summed cost
  basis (`entry_px x shares`) of open lots. Each lot counts from its `entry_ts` to its last `exit_ts`. This is the
  most money tied up at any moment, and is the denominator of **return on peak** = net P&L / peak capital.
  **P&L per dollar bought** = net P&L / total cost of all lots. These are reported for the combined, move and
  oracle-sweep runs because the $1,000 bankroll is rarely fully used.
- **Exposure** (`equity_daily.exposure`): time-weighted average cost basis held between 09:30 and 15:50, divided by
  the bankroll.

### 6.9 Perfect-foresight (oracle) mode

Every experiment reruns its engine with the signal replaced by the realised label on the same test days. This
measures what the trading rules could earn from a perfect signal, given the books.

| Where | Oracle signal | Notes |
|---|---|---|
| `scripts/run_all.py` (taker) | `p_cal = label` (1 or 0) | same Kelly sizing, so `p = 1` sizes at `floor(0.25 * equity / L)` capped by ask size and 400 shares |
| `scripts/run_maker.py` | `p_cal = maker label`, unfilled probes as 0, `hold_bids=True` | also sweeps the position cap over 10, 25, 50, 100 and 400 shares |
| `scripts/run_combined.py` | both taker and maker `p_cal = label`, nulls as 0, `hold_bids=True` | taker only, maker only and combined |
| `scripts/run_move.py` | `pred = realised move_<h>m` | per horizon, window and margin |
| `scripts/oracle_sweep.py` | `p_raw = p_cal = label` | rebuilt labels over a grid of rules, all days |

**`scripts/oracle_sweep.py`.**
- **Grid:** each `(profit_per_share, stop_distance)` in `--targets` x `--stops` (defaults 0.01, 0.02, 0.03 and
  0.03, 0.06, 0.10).
- **Per rule:** the script rebuilds the taker labels on every day with books in `[--start, --end]` (defaults
  2026-09-22 to 2026-12-04, overridable). It sets `p_raw = p_cal = label` and runs the taker engine over all those
  days, with no walk-forward.
- **Output:** for each rule, the label rates per outcome, days with a winning minute, net P&L, lots, days traded,
  hit rate, maximum drawdown, peak capital, return on peak and the three best days. The table goes to
  `<root>/reports/oracle_sweep.md`; copies are in `reports/2026-12-06_oracle_sweep_pmdata_only.md` and
  `reports/2026-12-07_december/oracle_sweep.md`.

**Why the oracle is an upper bound, not a guarantee.**
- Labels assume buying at the untouched best ask. In the backtest, earlier oracle lots deplete that ask until the
  book updates, so later lots fill worse and can still stop out.
- Take-profit sales walk the bids and can average below the target.
- For the maker, the label comes from a 1-share probe placed that minute. A larger or repriced order can fill at a
  different time.

### 6.10 Lifecycle of one simulated taker trade

```mermaid
sequenceDiagram
    participant G as Decision grid
    participant E as Engine
    participant R as BookReplay
    participant L as BookLedger
    participant P as Portfolio
    G->>E: grid minute t, session open to last entry
    E->>R: at(t + 500 ms, outcome)
    R-->>E: latest book with ts_recv at or before t + latency
    E->>E: check p_cal against entry_threshold, compute target_bid and stop
    E->>L: ask_quote(book, fill_fraction)
    L-->>E: best ask and shares still available
    E->>E: Kelly size capped by ask, position room, min order
    E->>L: buy at best ask
    L-->>E: Fill with taker fee, ask level depleted
    E->>P: open Lot with entry_ts t and fill_ts t + latency
    loop every later book update of this outcome
        R->>E: new book state
        E->>L: effective best bid
        alt best bid at or above target_bid
            E->>L: sell walking the bids
            E->>P: close_sold with reason take_profit
        else best bid at or below stop
            E->>L: sell walking the bids
            E->>P: close_sold with reason stop
        end
    end
    G->>E: closing exit at exit_time
    E->>E: pairs = min of Yes and No held
    alt both books absorb the pairs and sell value exceeds 1 dollar per pair
        E->>P: close_sold both legs with reason eod_sell
    else otherwise
        E->>P: close_merged at 0.50 per leg with reason eod_merge
    end
    E->>P: sell unpaired remainder into bids with reason eod_sell
    P-->>E: trade_log rows and equity_daily row
```

### 6.11 Engine outputs

| Engine | Return value | Decision log |
|---|---|---|
| Taker | `BacktestResult(trade_log, equity_daily, decisions)` | one row per minute and outcome with `skip_reason` (`no_prediction`, `no_book`, `book_too_old`, `below_threshold`, `no_ask`, `no_target`, `no_edge`, `min_order`), Kelly fraction and the binding cap |
| Maker / combined | `(BacktestResult, fills)` | actions `bid`, `reprice`, `keep`, `cancel`, `none`, `take`; `fills` carries markouts at 1, 5, 15 and 60 minutes |
| Move | `MoveResult(trade_log, equity_daily, decisions)` | actions `buy`, `skip`, `no_prediction`, `no_book`, `too_small`, with edge and cost |

`run_backtest(..., max_book_age_s=...)` skips taker entries whose book is older than the limit. `scripts/run_all.py`
uses `grid.old_book_report_s` = 900 s for its book-age split.

### 6.12 Backtest configuration parameters

Settings from the YAML configs (`src/pmedge/config.py`). Only market identity, data range and tick size differ
between the two markets.

| Parameter | Meaning | June (`config/default.yaml`) | December (`config/december.yaml`) | Read by |
|---|---|---|---|---|
| `market.name` | market question | "AI bubble burst by June 30, 2027?" | "AI bubble burst in 2026?" | reports |
| `market.pmdata_slug` | pmdata file name | `ai-bubble-burst-by-june-30-2027` | `ai-industry-downturn-by-december-31-2026-857` | `load_pmdata.py` |
| `market.opened` | market open date | 2026-09-22 | 2025-11-20 | reference |
| `market.tick_size` | price grid | 0.01 | 0.001 | targets, stops, `maker_target`, `target_bid` |
| `data.root` | data folder | `data` | `data_dec` | all stages |
| `data.history_start` | default first day | 2026-09-22 | 2026-03-16 | scripts |
| `data.history_end` | default last day | 2026-12-07 | 2026-11-13 | scripts |
| `grid.snapshot_interval_s` | decision grid step | 60 | 60 | all engines, labels, features |
| `grid.stale_book_s` | live recorder staleness | 30 | 30 | live recorder only |
| `grid.old_book_report_s` | book-age split | 900 | 900 | `run_all.py` (`max_book_age_s`) |
| `session.session_start` | first decision (ET) | 09:30 | 09:30 | all engines |
| `session.last_entry` | last entry (ET) | 15:30 | 15:30 | all engines |
| `session.exit_time` | closing exit (ET) | 15:50 | 15:50 | all engines |
| `trading.profit_per_share` | target per share after fees | 0.01 | 0.01 | taker and maker targets and Kelly win; overridden to 0.0025 / 0.005 / 0.01 by `run_combined.py`; not used by move |
| `trading.stop_distance` | stop below entry | 0.06 | 0.06 | all engines |
| `trading.entry_threshold` | minimum calibrated `p` | 0.60 | 0.60 | taker, maker, combined |
| `trading.kelly_fraction` | Kelly multiplier | 0.25 | 0.25 | taker, maker, combined |
| `trading.max_position_per_side` | share cap per outcome | 400 | 400 | all engines |
| `trading.fill_fraction` | share of displayed best ask we may take | 1.0 | 1.0 | taker buys (all engines); `run_all.py` also 0.5, 0.25 |
| `trading.latency_ms` | decision-to-execution delay | 500 | 500 | all engines and labels |
| `trading.fee_rate` | taker fee rate | 0.04 | 0.04 | all engines |
| `trading.min_order_shares` | smallest order | 5 | 5 | all engines |
| `trading.bankroll` | starting equity ($) | 1000.0 | 1000.0 | Kelly equity, exposure, metrics |
| `trading.fixed_shares` | fixed size instead of Kelly | null | null | taker engine; set by `threshold_sweep.py` |
| `model.train_window_days` | training window | 20 | 20 | overridden per window by the scripts |
| `model.window_mode` | rolling or expanding | rolling | rolling | `make_folds` |
| `model.window_sweep` | windows run | [10, 20, 30] | [10, 20, 30] | `run_all.py`, `run_maker.py` |
| `model.calib_days` | calibration days per fold | 2 | 2 | all walk-forwards |
| `model.test_days` | test days per fold | 1 | 1 | all walk-forwards |
| `model.xgb.*` | XGBoost parameters | depth 3, 200 trees, lr 0.05, subsample 0.8, colsample 0.8, min child weight 5 | same | classifier and regressor |

`src/pmedge/config.py` has its own code defaults. They match the YAML except `TradingCfg.profit_per_share`,
whose code default is 0.03; both YAML files set 0.01. The universe (`symbols`, `named_stocks`, `thresholds`) is
identical in both files and feeds only the features (Section 3).

Constants and script arguments that are not in the YAML:

| Constant / argument | Value | Location |
|---|---|---|
| Book depth kept per side | 20 levels | `BookReplay(depth=20)`, `src/pmedge/store/book.py` |
| Queue cancel rule | `proportional` (alternative `none`) | `QueueSim`, `run_maker.py --credits`, `run_combined.py --credit` |
| Trade-lag window for drop credits | 5.0 s | `QueueSim(trade_lag_s=5.0)` |
| Maker tape start | open minus 60 s | `maker_engine.py`, `labels/maker.py` |
| Markout horizons | 1, 5, 15, 60 min | `MARKOUTS_MIN`, `labels/maker.py` |
| Move horizons | 15, 30, 60 min | `HORIZONS`, `run_move.py --horizons` |
| Move windows | 10, 20, 30 days | `run_move.py --windows` |
| Move size | 50 shares | `MoveRule.shares`, `run_move.py --shares` |
| Move margins | 0 and 0.01 | `run_move.py --margins` |
| Move stop | on | `MoveRule.use_stop` |
| Regression objective / target clip | `reg:squarederror` / none | `run_move.py --objective`, `--clip` |
| Linear calibration slope bounds; minimum rows | [0, 1.5]; 10 | `linear_calibration` |
| XGBoost fixed arguments | `tree_method="hist"`, `random_state=0`, `n_jobs=4` | `model/train.py`, `model/regression.py` |
| Combined targets / window | 0.0025, 0.005, 0.01 / 10 days | `run_combined.py` |
| Taker fill-fraction sweep | 1.0, 0.5, 0.25 | `FILLS`, `run_all.py` |
| Maker oracle position caps | 10, 25, 50, 100, 400 | `CAPS`, `run_maker.py` |
| Oracle sweep defaults | targets 0.01, 0.02, 0.03; stops 0.03, 0.06, 0.10; 2026-09-22 to 2026-12-04 | `oracle_sweep.py` |
| Numerical tolerance | 1e-9 | `EPS` in `fills.py`, `lots.py`, `queue.py`, `sizing.py` |

## 7. Evaluation methodology

This section defines how every number in Section 8 was produced. Model internals are in Sections 3
to 5, and the execution simulator is in Section 6.

### 7.1 Walk-forward protocol

All model results are out-of-sample. The fold generator `make_folds` in
`src/pmedge/model/walkforward.py` works on the ordered list of trading days that have both
features and labels:

```text
for each test day i (starting at index window + calib_days, stepping by test_days):
    train  = the `window` trading days before the calibration block   (rolling mode)
    calib  = the `calib_days` trading days immediately before day i
    test   = day i  (test_days = 1)
```

- **Window mode:** `rolling` (`config/default.yaml` and `config/december.yaml`, `model.window_mode`).
  The training window is swept over 10, 20 and 30 trading days (`model.window_sweep`).
- **Calibration:** 2 trading days (`model.calib_days`). Classifiers are calibrated with an isotonic
  calibrator (`src/pmedge/model/calibrate.py`). The move regression uses a linear rescale for its
  `pred_cal` output (`reports/2026-12-06_move_run/report.md`).
- **Test:** 1 trading day per fold (`model.test_days`). The code asserts that no test day is in its
  fold's training or calibration set. Labels never run past the 15:50 ET exit time, so labels from
  different days do not overlap.
- **Hyperparameters:** the XGBoost settings are fixed in the config (`max_depth` 3, 200 trees,
  learning rate 0.05, subsample 0.8, colsample 0.8, `min_child_weight` 5). They were not tuned on
  any test data. Only trading-rule parameters (target, stop, threshold, size, horizon, margin) were
  swept.
- **Which windows each experiment uses:** the taker, maker and move experiments run all three
  windows. The combined-chooser and threshold-sweep experiments use the 10-day window only. The
  oracle sweeps are not walk-forward experiments: they apply perfect labels to every day in the
  sample.

Test-day counts follow from the sample length: a window of N days yields (days − N − 2) test days.

| Market | Trading days | Window | Test days | First test day | Last test day |
|---|---|---|---|---|---|
| June 2027 | 39 | 10 | 27 | 2026-10-08 | 2026-11-13 |
| June 2027 | 39 | 20 | 17 | 2026-10-22 | 2026-11-13 |
| June 2027 | 39 | 30 | 7 | 2026-11-05 | 2026-11-13 |
| December 2026 | 170 | 10 | 158 | 2026-04-01 | 2026-11-13 |
| December 2026 | 170 | 20 | 148 | 2026-04-16 | 2026-11-13 |
| December 2026 | 170 | 30 | 138 | 2026-04-30 | 2026-11-13 |

Sources: `reports/2026-12-06_pmdata_only_run/report.md`, `reports/2026-12-07_december/taker/report.md`.

The windows are tested on different, nested sets of days, so results for different windows are not
directly comparable. On the June market the 30-day window's seven test days start on 2026-11-05,
which is the market's largest jump day.

### 7.2 Baselines and ceilings

| Reference | Definition | Role |
|---|---|---|
| Do nothing | $0 P&L, no capital used | The economic null. A strategy must beat it after fees. |
| Base-rate Brier | Brier score of a constant forecast equal to the label base rate | Calibration null for classifiers. A model with a higher Brier than this is worse than a constant. |
| "No move" forecast | Predict a midpoint change of zero | Null for the move regression. Measured by `R2 vs zero` below. |
| Perfect-foresight oracle | Same rules, sizing, fills and fees, with the model output replaced by the realised label (`p_cal` = 1 or 0) or by the realised move | Ceiling for the trading rules |

The oracle is a ceiling and not a strategy, because it uses information that is only known after
the decision. It is also not a strict mathematical bound. In the oracle, labels describe buying at
the untouched best ask. The simulated buys deplete that ask until the book next updates, so later
oracle lots fill at worse prices than their labels assumed and can still stop out. Take-profit
sales also walk the bid book (`reports/2026-12-06_pmdata_only_run/report.md`, oracle note). For the
maker strategy the label is a 1-share probe, so a 400-share order can fill at a different time
(`reports/2026-12-06_maker_run/report.md`, Rules). For these reasons an oracle can lose money: the
June maker oracle loses $10.02. The ceiling applies to the trading rules as specified, not to every
possible strategy on the market. Walk-forward oracle rows use the same test days as the model rows.
The oracle sweeps (`*oracle_sweep*.md`) use every day in the sample.

### 7.3 Metric definitions

Backtest metrics come from `compute()` in `src/pmedge/report/metrics.py`. A **lot** is one entry.
Partial-exit rows are summed per lot, and the lot's exit reason is the reason that covers the most
shares. Daily return is r_d = pnl_d / equity_{d−1}, starting from the $1,000 bankroll.

| Metric | Definition |
|---|---|
| `test_days` | Walk-forward test days in the run |
| `lots` | Number of lots (entries) |
| `net_pnl` | Σ lot P&L, after entry and exit fees |
| `pnl_per_share` | net_pnl / Σ shares across lots |
| `total_return` | Σ daily P&L / bankroll |
| `max_drawdown` | max_t (running peak_t − equity_t), with the starting bankroll counted as a peak; `max_drawdown_pct` = that drawdown / the peak at that point |
| `sharpe_daily` | mean(r) / sd(r), sample sd (ddof = 1) over test days |
| `sharpe_annual` | sharpe_daily × √252 |
| `sortino_annual` | mean(r) / √mean(min(r, 0)²) × √252; n/a when no day is negative |
| `calmar` | total_return / max_drawdown_pct |
| `hit_rate` | Share of lots whose exit reason is `take_profit` |
| `win_rate` | Share of lots with P&L > 0 |
| `avg_win`, `avg_loss` | Mean P&L of winning lots and of losing lots |
| `profit_factor` | Σ winning P&L / −Σ losing P&L |
| `expectancy` | Mean P&L per lot |
| `shares_per_day` | Σ shares / test days |
| `exposure` | Mean of the daily exposure (open position value as a share of bankroll) |
| `days_traded` | Test days with at least one trade |
| `fees` | Σ entry fees + Σ exit fees |
| `exit_mix` | Share of lots by exit reason: `take_profit`, `stop`, `eod_merge`, `eod_sell` |
| `peak_capital` (`capital_stats`) | Maximum over time of Σ (entry price × shares) across open lots |
| `total_bought` | Σ entry price × shares over all lots |
| `return_on_peak` | net_pnl / peak_capital |
| `pnl_per_dollar` | net_pnl / total_bought |

Classifier metrics (`prediction_metrics` in `metrics.py`, per outcome Yes or No, pooled over all
test minutes with a label):

| Metric | Definition |
|---|---|
| `base_rate` | mean(y) over test minutes |
| `brier` | mean((p_cal − y)²) |
| `brier_base_rate` | mean((ȳ − y)²) with ȳ the test-set mean. This is slightly optimistic, because ȳ is not known in advance. The per-fold table in each report uses the training-set mean instead. |
| `auc_pooled` | ROC AUC of p_cal against y, pooled across folds (the per-fold `auc` in `walkforward.py` uses p_raw) |
| `n_above_threshold` | Test minutes with p_cal ≥ entry threshold (0.6) |
| `precision_at_threshold` | mean(y) over those minutes |

Other diagnostics:

| Metric | Source | Definition |
|---|---|---|
| Top-q% hit rate | `scripts/threshold_sweep.py` | mean(y) over the round(q·n) test minutes with the highest p_raw, for q ∈ {0.1, 0.5, 1, 5, 10}% |
| Days with a win | `scripts/threshold_sweep.py` | Test days that contain at least one minute with label = 1 |
| Break-even win rate | `scripts/threshold_sweep.py` | L / (W + L), where W is the target and L is the stop distance plus both taker fees |
| Markout (N min) | maker reports | Midpoint N minutes after a fill minus the fill price, in cents. Negative means adverse selection. |
| `corr`, `spearman` | `src/pmedge/model/regression.py` | Pearson and rank correlation of predicted and realised move |
| `R2 vs zero` | `regression.py` | 1 − SSE / Σy²: skill relative to predicting no move |
| `R2` | `regression.py` | 1 − SSE / Σ(y − ȳ)², using the test mean (not knowable in advance) |
| `sign_hit` | `regression.py` | Share of minutes with a non-zero move where the predicted sign matches the realised sign |

### 7.4 Cost and execution assumptions

The simulator is described in Section 6. The assumptions that drive the results are listed here.
Values are from `config/default.yaml` and `config/december.yaml`, which differ only in market,
data folder and tick size.

| Item | Value |
|---|---|
| Taker fee | `shares × 0.04 × p × (1 − p)` (`src/pmedge/fees.py`): about 0.51¢ per share at p = 0.15 and 1.0¢ at p = 0.50, charged on entry and on exit |
| Maker fee | 0. No maker rebate is counted, which is conservative. |
| Merge of a Yes+No pair | $1.00, free. The closing exit takes the better of merging or selling. |
| Profit target | 1¢ per share after fees (`profit_per_share: 0.01`), swept from 0.25¢ to 3¢ |
| Stop | 6¢ below entry (`stop_distance: 0.06`), swept from 3¢ to 10¢ in the oracle sweeps |
| Entry window / exit | Entries 09:30 to 15:30 ET. Forced exit at 15:50 ET. |
| Sizing | Fractional Kelly 0.25, at most 400 shares per side, at least 5 shares. Fixed sizes of 10 or 50 shares in the threshold sweeps, and 50 shares in the move model. |
| Entry threshold | p_cal ≥ 0.60 (swept from 0.05 to 0.60) |
| Latency | 500 ms |
| Fill fraction | 1.0, with 0.5 and 0.25 as sensitivity checks |
| Bankroll | $1,000 |
| Tick | 1¢ (June market), 0.1¢ (December market) |

With a 1¢ target and a 6¢ stop the trade pays roughly 1 to lose 6 plus fees. Its break-even win
rate is therefore high: 88.3% on the June market and 86.5% to 87.6% on the December market
(`reports/2026-12-06_threshold_sweep/report.md`, `reports/2026-12-07_december/thresholds/report.md`).
For the maker rule it is about 87% (`reports/2026-12-06_maker_run/report.md`, Rules).

### 7.5 Statistical caveats

- **The effective sample size is days, not minutes.** On the June 10-day test set, the 1¢ taker
  labels are positive on 1 test day for each outcome. On the December test set they are positive
  on 7 days (Yes) and 5 days (No) out of 158
  (`reports/2026-12-06_threshold_sweep/report.md`, `reports/2026-12-07_december/thresholds/report.md`).
  Labels on consecutive minutes share most of their future path and are strongly autocorrelated.
  Pooled AUCs over tens of thousands of minutes therefore carry far less information than the
  minute count suggests. No report computes confidence intervals.
- **Risk ratios on one or two traded days are not informative.** For example, the June taker
  oracle shows annualised Sharpe ratios from 3.06 to 6.00 from a single traded day
  (`reports/2026-12-06_pmdata_only_run/report.md`).
- **Multiple testing.** For each market, the reports contain about 110 model-driven
  configurations. The June market also has a 36-row clipped-target rerun of the move model.

  | Experiment | Configurations |
  |---|---|
  | Taker | 3 windows × 3 fill fractions, plus a book-age filter |
  | Threshold sweep | 3 targets × 8 thresholds × 2 sizes = 48 |
  | Maker | 2 cancel rules × 3 windows |
  | Combined | 3 targets × 3 strategies |
  | Move | 3 horizons × 3 windows × 2 prediction types × 2 margins = 36 |

  Under the null hypothesis of no skill, the best of about 110 noisy P&L figures is expected to be
  positive by chance. No correction for multiple testing is applied, and none is needed to reach the
  conclusion: no configuration is positive by an economically meaningful amount, and the single
  positive figure (+$2.57, one lot) is what selection noise would produce.
- **Researcher degrees of freedom.** The default profit target was lowered from 3¢ to 1¢ after the
  first run (`config/default.yaml` comment; `reports/2026-12-06_first_run/report.md` uses 3¢). The
  maker, combined and move models were added after earlier models failed. Because none of the
  additions produced a profit, this sequential search does not inflate any reported edge. It would
  matter if a later variant had succeeded.

---

## 8. Results

All figures in this section are walk-forward test-day results after fees, unless the row is marked
as an oracle or ceiling. Only results computed from pmdata order books are reported. Earlier
results that used Predexon snapshot books are superseded (see the Appendix) and are excluded.

### 8.1 Headline comparison

| | June 2027 market | December 2026 market |
|---|---|---|
| Sample | 39 trading days (2026-09-22 to 2026-11-13) | 170 trading days (2026-03-16 to 2026-11-13) |
| Test days, 10-day window | 27 | 158 |
| Best model result | $0.00 (most configurations never trade) | +$2.57 (move model, 1 lot) |
| Worst model result | -$101.62 (move model, 15 min, 30-day window) | -$1,539.57 (move model, 15 min, 10-day window, raw predictions) |
| Taker, Kelly, 1¢ target | $0.00, no trades in any window | -$9.13 / -$73.35 / -$319.68 (10 / 20 / 30-day window) |
| Maker, 1¢ exit | -$9.58 to $0.00 | -$226.12 to -$275.50 |
| Combined chooser | -$9.58 at every target | -$234.84 to -$247.44 |
| Best perfect-foresight ceiling | +$53.49 (taker sweep, all 39 days, 3¢ / 10¢) | +$194.04 (combined, 1¢, test days) |
| Taker 1¢ pooled AUC (Yes / No), 10-day window | 0.462 / 0.462 | 0.466 / 0.480 |

Sources: `reports/2026-12-06_pmdata_only_run/report.md`, `reports/2026-12-06_maker_run/report.md`,
`reports/2026-12-06_combined_run/report.md`, `reports/2026-12-06_move_run/report.md`,
`reports/2026-12-06_oracle_sweep_pmdata_only.md`, `reports/2026-12-07_december/*/report.md`.

### 8.2 June 2027 market ("AI bubble burst by June 30, 2027?")

#### 8.2.1 Market microstructure

The June market trades on a 1¢ grid. Its Yes midpoint stays flat for long stretches between a few
jump days.

| Statistic | Value | Source |
|---|---|---|
| Trading days with pmdata books | 39 | `reports/2026-12-06_pmdata_only_run/report.md` |
| Label base rate, 1¢ target / 6¢ stop, all days (Yes / No) | 1.0% / 2.0% | same, Labels table |
| Label stop rate (Yes / No) | 2.9% / 1.9% | same |
| Median book age at decision minutes | 7.7 s | same |
| Round-trip cost (Yes spread plus taker fees) | about 3 to 5¢ | `reports/2026-12-06_move_run/report.md` |
| Yes price range and median spread | not reported in any repo report | n/a |

| Horizon | Minutes | No move | Mean abs move | 95th pct abs | Abs move ≥ 2¢ | ≥ 3¢ |
|---|---|---|---|---|---|---|
| 15 min | 14,050 | 94.3% | 0.09¢ | 0.50¢ | 1.2% | 0.6% |
| 30 min | 14,050 | 91.3% | 0.15¢ | 0.50¢ | 2.1% | 1.2% |
| 60 min | 14,050 | 87.0% | 0.26¢ | 1.00¢ | 3.7% | 2.0% |

Source: `reports/2026-12-06_move_run/report.md`, "How big are the moves".

The mean absolute 60-minute move (0.26¢) is about one-fifteenth of the smallest round-trip cost
(3¢).

**Concentration on a few days.** The perfect-foresight taker sweep makes all of its profit on
2026-11-05 and 2026-09-22 and trades on only 2 of 39 days in every row. Every move-model oracle with
a 1¢ margin earns its full profit on 2026-11-05. 2026-09-22 falls inside training windows, not test
days. On the test days the 1¢ taker labels are positive on 1 day for each outcome
(`reports/2026-12-06_oracle_sweep_pmdata_only.md`, `reports/2026-12-06_move_run/report.md`,
`reports/2026-12-06_threshold_sweep/report.md`).

#### 8.2.2 Models versus ceilings

| Model / setup | Window | Lots | Days traded | Win rate | Net P&L | Ceiling (same rules) | Source |
|---|---|---|---|---|---|---|---|
| Taker, Kelly, 1¢ / 6¢, threshold 0.6 | 10 / 20 / 30 | 0 | 0 | n/a | $0.00 | +$13.80 (5 lots, 1 day) | `2026-12-06_pmdata_only_run` |
| Taker, Kelly, 0.25¢ or 0.5¢ target | 10 | 1 | 1 | 0.0% | -$9.58 | -$5.73 / -$5.74 | `2026-12-06_combined_run` |
| Taker threshold sweep, 1¢, threshold 0.05 to 0.2, 10 or 50 shares | 10 | 160 / 32 | 2 | 50.0% | -$20.31 | n/a | `2026-12-06_threshold_sweep` |
| Taker threshold sweep, 2¢ and 3¢ targets | 10 | 160 / 32 or 0 | 2 or 0 | 50.0% | -$20.31 or $0.00 | n/a | `2026-12-06_threshold_sweep` |
| Taker threshold sweep, threshold ≥ 0.3 | 10 | 0 | 0 | n/a | $0.00 | n/a | `2026-12-06_threshold_sweep` |
| Maker, 1¢ exit, proportional cancels | 10 | 2 | 2 | 0.0% | -$9.58 | -$10.02 | `2026-12-06_maker_run` |
| Maker, 1¢ exit, proportional cancels | 20 | 2 | 2 | 0.0% | -$9.58 | -$10.57 | `2026-12-06_maker_run` |
| Maker, 1¢ exit, proportional cancels | 30 | 1 | 1 | 0.0% | -$2.83 | -$10.51 | `2026-12-06_maker_run` |
| Maker, worst-case cancels | 10 / 20 / 30 | 0 | 0 | n/a | $0.00 | -$18.93 | `2026-12-06_maker_run` |
| Combined chooser, 0.25¢ / 0.5¢ / 1¢ | 10 | 2 | 2 | 0.0% | -$9.58 | -$15.79 / -$15.79 / -$8.51 | `2026-12-06_combined_run` |
| Move, 15 min, raw, 0¢ margin | 30 | 147 | 1 | 9.5% | -$101.62 | +$16.52 | `2026-12-06_move_run` |
| Move, 15 min, raw, 1¢ margin | 30 | 62 | 1 | 0.0% | -$86.55 | +$20.03 | `2026-12-06_move_run` |
| Move, 30 min, raw, 0¢ margin | 10 | 20 | 1 | 0.0% | -$18.83 | +$21.73 | `2026-12-06_move_run` |
| Move, 60 min, raw, 0¢ margin | 10 | 35 | 2 | 0.0% | -$24.02 | +$25.97 | `2026-12-06_move_run` |
| Move, 30 min, raw, 1¢ margin | 10 | 3 | 1 | 0.0% | -$2.75 | +$26.88 | `2026-12-06_move_run` |
| Move, any horizon, calibrated predictions | all | 0 | 0 | n/a | $0.00 | +$13.61 to +$27.86 | `2026-12-06_move_run` |

Paths are under `reports/`. In the threshold sweep, the 10-share and 50-share runs bought the same
total number of shares, so their P&L is identical. In the combined runs the chooser made exactly the
maker's trades, because the taker model never passed its threshold at the 1¢ target. The June move
results are fragile. With training targets clipped at 2¢ (`reports/2026-12-06_move_run/report_clip2c.md`),
the -$101.62 configuration makes no trades.

**Perfect-foresight taker sweep over all 39 days** (Kelly sizing, rules as above):

| Target (¢) | Stop (¢) | Net P&L | Lots | Days traded | Hit rate | Best day |
|---|---|---|---|---|---|---|
| 1 | 3 | -$0.51 | 16 | 2 | 94% | 2026-11-05 +$7 |
| 1 | 6 | +$8.16 | 11 | 2 | 100% | 2026-11-05 +$14 |
| 1 | 10 | +$5.59 | 12 | 2 | 92% | 2026-11-05 +$10 |
| 2 | 3 | +$18.77 | 15 | 2 | 93% | 2026-11-05 +$23 |
| 2 | 6 | +$23.59 | 10 | 2 | 100% | 2026-11-05 +$25 |
| 2 | 10 | +$11.44 | 12 | 2 | 92% | 2026-11-05 +$12 |
| 3 | 3 | +$48.74 | 15 | 2 | 93% | 2026-11-05 +$33 |
| 3 | 6 | +$49.02 | 25 | 2 | 100% | 2026-11-05 +$32 |
| 3 | 10 | +$53.49 | 28 | 2 | 100% | 2026-11-05 +$32 |

Source: `reports/2026-12-06_oracle_sweep_pmdata_only.md`.

**Maker ceiling by position cap** (10-day test days, proportional cancels): +$1.00 at 10 shares,
+$2.26 at 25, +$3.50 at 50, +$3.33 at 100 and -$10.02 at 400. Larger resting orders wait behind more
of the queue and get worse fills. Under the worst-case cancel rule the ceiling is negative at every
cap (-$0.32 to -$18.93) (`reports/2026-12-06_maker_run/report.md`).

![June maker equity, proportional cancels](reports/2026-12-06_maker_run/equity_proportional.png)

*June maker model, walk-forward equity for the three windows (`reports/2026-12-06_maker_run/equity_proportional.png`).*

#### 8.2.3 Discrimination

| Model | Statistic | 10-day | 20-day | 30-day |
|---|---|---|---|---|
| Taker 1¢, Yes | pooled AUC (p_cal) | 0.462 | 0.440 | 0.348 |
| Taker 1¢, No | pooled AUC (p_cal) | 0.462 | 0.439 | 0.346 |
| Taker 1¢, Yes / No | max p_cal (threshold 0.6) | 0.20 / 0.26 | 0.20 / 0.26 | 0.20 / 0.26 |
| Taker 1¢, Yes / No | Brier vs base-rate Brier | 0.0182 vs 0.0149 / 0.0245 vs 0.0190 | 0.0288 vs 0.0234 / 0.0389 vs 0.0298 | 0.0700 vs 0.0548 / 0.0944 vs 0.0692 |
| Maker, proportional (Yes / No, filled probes) | AUC | 0.330 / 0.510 | 0.244 / 0.447 | 0.231 / 0.500 |
| Maker, worst case (Yes / No) | AUC | 0.281 / 0.500 | 0.244 / 0.500 | 0.202 / 0.500 |

Sources: `reports/2026-12-06_pmdata_only_run/report.md`, `reports/2026-12-06_maker_run/report.md`.

- **Ranking check (10-day window, 9,747 test minutes):** at every target (1, 2 and 3¢) and for both
  outcomes, the top 0.1%, 0.5%, 1%, 5% and 10% of minutes ranked by the model have a 0.0% win rate.
  The base rates are 1.3% to 1.9% (`reports/2026-12-06_threshold_sweep/report.md`).
- **Other targets:** at the 0.25¢ and 0.5¢ targets the No-side taker AUC is 0.641 (base rate
  3.3%), the only June taker AUC above 0.55. It did not produce a profitable trade (`reports/2026-12-06_combined_run/report.md`).
- **Move regression:** the pooled out-of-sample correlation ranges from -0.111 to +0.042 across 18
  horizon × window × prediction cells. `R2 vs zero` is negative in every cell (-0.026 to -3.134).
  The sign-hit rate is 37.9% to 53.0% for raw predictions (`reports/2026-12-06_move_run/report.md`).

The Brier score is worse than the base-rate forecast in every window, and no minute reaches the
0.6 entry threshold. The taker model therefore neither ranks nor calibrates on this market.

#### 8.2.4 Maker fill quality (June)

| Outcome | Cancel rule | Fill rate | Win given fill | Markout 1 / 5 / 15 / 60 min (¢) |
|---|---|---|---|---|
| Yes | proportional | 19.1% | 14.0% | -0.667 / -0.808 / -0.767 / -0.758 |
| No | proportional | 16.8% | 22.8% | +0.148 / +0.103 / +0.142 / -0.566 |
| Yes | none (worst case) | 14.3% | 5.5% | -1.118 / -1.251 / -1.238 / -1.216 |
| No | none (worst case) | 10.3% | 6.1% | -0.294 / -0.300 / -0.356 / -1.978 |

Source: `reports/2026-12-06_maker_run/report.md`, maker labels (1-share probe each minute, all 39 days).

On the June market a filled Yes bid is adversely selected at every horizon. A filled No bid is
adversely selected at 60 minutes, and at every horizon under the worst-case queue rule.

### 8.3 December 2026 market ("AI bubble burst in 2026?")

#### 8.3.1 Market microstructure

| Statistic | Value | Source |
|---|---|---|
| Trading days with pmdata books and stock data | 170 | `reports/2026-12-07_december/README.md` |
| Tick | 0.1¢ | `config/december.yaml` |
| Yes price range (median) | 6¢ to 36¢ (about 15¢) | `reports/2026-12-07_december/README.md` |
| Median spread | 0.9¢ | same |
| Daily high-low range of the midpoint, median | 0.6¢ | same |
| Days with a high-low range ≥ 1¢ / ≥ 2¢ / ≥ 5¢ | 60 / 29 / 7 of 170 | same |
| Label base rate, 1¢ / 6¢, all days (Yes / No) | 2.5% / 0.8% | `reports/2026-12-07_december/taker/report.md` |
| Median book age at decision minutes | 41.8 s | same |

| Horizon | Minutes | No move | Mean abs move | 95th pct abs | Abs move ≥ 2¢ | ≥ 3¢ |
|---|---|---|---|---|---|---|
| 15 min | 61,370 | 73.9% | 0.08¢ | 0.35¢ | 0.6% | 0.4% |
| 30 min | 61,370 | 65.8% | 0.15¢ | 0.65¢ | 1.3% | 0.8% |
| 60 min | 61,370 | 56.6% | 0.24¢ | 1.05¢ | 2.5% | 1.4% |

Source: `reports/2026-12-07_december/move/report.md`.

The December market moves more often than the June market: the midpoint changes over 60 minutes in
43.4% of minutes, against 13.0% on the June market. The typical move is the same size, about a
quarter of a cent per hour.

**Concentration on a few days.**

- The Kelly taker oracle trades on 9, 8 and 7 test days (10, 20 and 30-day windows) out of 158,
  148 and 138 (`taker/report.md`).
- In the all-days oracle sweep, 2026-11-05 is the best day in every row (+$19 to +$45 of rows
  totalling $50.25 to $96.14), followed by 2026-04-15, 2026-05-07 and 2026-11-12 (`oracle_sweep.md`).
- The best move-model oracle (30 min, 30-day window, 1¢ margin) earns +$84.14. Its best two
  days are 2026-11-05 (+$47.01) and 2026-11-12 (+$16.11), and without them it earns +$21.03
  (`move/report.md`).
- The maker oracle is less concentrated. It trades on 34 of 158 days with a 96.7% take-profit rate
  (`maker/report.md`).

Paths are under `reports/2026-12-07_december/`.

#### 8.3.2 Taker model (Kelly, 1¢ target, 6¢ stop, threshold 0.6)

| Metric | 10-day | 20-day | 30-day | Oracle 10 / 20 / 30-day |
|---|---|---|---|---|
| Net P&L | -$9.13 | -$73.35 | -$319.68 | +$67.38 / +$58.38 / +$50.24 |
| Lots | 16 | 18 | 111 | 124 / 100 / 81 |
| Days traded / test days | 3 / 158 | 5 / 148 | 7 / 138 | 9 / 8 / 7 |
| P&L per share | -0.76¢ | -3.66¢ | -6.00¢ | 1.24¢ / 1.31¢ / 1.24¢ |
| Hit rate (take-profit) | 0.0% | 0.0% | 0.0% | 100.0% |
| Exit mix: stop / closing sale | 0.0% / 100.0% | 22.2% / 77.8% | 70.3% / 29.7% | 0.0% / 0.0% |
| Max drawdown | $9.13 (0.9%) | $73.35 (7.3%) | $319.68 (32.0%) | $2.36 |
| Sharpe (annualised) | -1.98 | -2.06 | -1.98 | 3.12 / 2.94 / 2.75 |
| Fees | $6.45 | $15.47 | $56.22 | $57.46 / $45.73 / $41.49 |
| Net P&L at fill fraction 0.5 / 0.25 | -$9.07 / -$9.69 | -$72.91 / -$64.52 | -$209.84 / -$158.88 | n/a |

Source: `reports/2026-12-07_december/taker/report.md`.

Not one of the model's 145 lots reached its target. Restricting decisions to books no more than 15
minutes old leaves every figure unchanged. Lowering the fill fraction shrinks the 30-day loss, which
shows that the losses scale with position size and are not a fill artefact. In the equity chart,
most of the 30-day window's loss falls at the end of April, at the start of its test period.

![December taker equity](reports/2026-12-07_december/taker/equity.png)

*December taker model, walk-forward equity and drawdown (`reports/2026-12-07_december/taker/equity.png`).*

![December taker calibration, 10-day window](reports/2026-12-07_december/taker/calibration_w10.png)

*Calibration on test days, 10-day window. Every bin above p ≈ 0 has an observed hit rate near zero
(`reports/2026-12-07_december/taker/calibration_w10.png`).*

#### 8.3.3 Taker threshold sweep (fixed size, Kelly off, 10-day window, 158 test days)

| Target | Size | Best threshold (P&L) | Worst threshold (P&L) | Win rate range | Break-even win rate |
|---|---|---|---|---|---|
| 1¢ | 10 sh | 0.5 (-$25.72) | 0.05 (-$236.00) | 0.0% to 26.8% | 86.5% to 87.4% |
| 1¢ | 50 sh | 0.5 / 0.6 (-$39.56) | 0.05 (-$396.25) | 0.0% to 16.9% | 86.8% to 87.6% |
| 2¢ | 10 sh | 0.6 (-$0.14, 2 lots) | 0.05 (-$203.56) | 0.0% to 23.2% | 75.8% to 77.4% |
| 2¢ | 50 sh | 0.6 (-$0.69, 2 lots) | 0.05 (-$349.16) | 0.0% to 13.7% | 75.8% to 77.9% |
| 3¢ | 10 sh | 0.6 ($0.00, no trades); 0.5 (-$1.48) | 0.1 / 0.15 (-$156.80) | 0.0% to 30.8% | 67.4% to 69.4% |
| 3¢ | 50 sh | 0.6 ($0.00, no trades); 0.5 (-$2.60) | 0.1 / 0.15 (-$284.32) | 0.0% to 17.9% | 67.6% to 70.1% |

Source: `reports/2026-12-07_december/thresholds/report.md`.

No threshold, size or target is profitable. The highest observed win rate (30.8%) is less than half
of the lowest break-even win rate (67.4%).

#### 8.3.4 Maker model (resting bid, 1¢ exit)

| Cancel rule | Window | Net P&L | Lots | Days traded | Hit rate | Avg win | Avg loss | Stops / closing sales | Oracle |
|---|---|---|---|---|---|---|---|---|---|
| proportional | 10 | -$233.53 | 33 | 18 / 158 | 36.4% | $2.15 | -$13.08 | 12.1% / 51.5% | +$157.13 |
| proportional | 20 | -$226.12 | 30 | 15 / 148 | 43.3% | $2.50 | -$15.21 | 13.3% / 43.3% | +$140.02 |
| proportional | 30 | -$232.18 | 34 | 16 / 138 | 47.1% | $2.19 | -$14.84 | 11.8% / 41.2% | +$132.02 |
| none (worst case) | 10 | -$275.50 | 29 | 17 / 158 | 37.9% | $2.95 | -$17.11 | 17.2% / 44.8% | +$156.00 |
| none (worst case) | 20 | -$240.15 | 27 | 15 / 148 | 40.7% | $2.95 | -$17.04 | 14.8% / 44.4% | +$139.17 |
| none (worst case) | 30 | -$244.41 | 26 | 16 / 138 | 42.3% | $3.32 | -$18.73 | 15.4% / 42.3% | +$131.17 |

Source: `reports/2026-12-07_december/maker/report.md`.

The model wins on 36% to 47% of lots, against a break-even of about 87%. Its average loss is 5 to 7
times its average win. The oracle, which takes only bids whose probe would win, closes 96% to 98% of
lots at the target.

**Maker ceiling by position cap** (10-day window, proportional cancels): +$5.07 at 10 shares, +$12.03
at 25, +$23.05 at 50, +$42.75 at 100 and +$157.13 at 400. Unlike on the June market, the ceiling
keeps growing with size up to the 400-share cap (`maker/report.md`).

| Outcome | Cancel rule | Fill rate | Win given fill | Markout 1 / 5 / 15 / 60 min (¢) |
|---|---|---|---|---|
| Yes | proportional | 23.3% | 21.4% | +0.214 / +0.167 / +0.111 / +0.023 |
| No | proportional | 22.7% | 19.0% | -0.146 / -0.183 / -0.129 / -0.035 |
| Yes | none | 22.0% | 19.5% | +0.168 / +0.120 / +0.059 / -0.028 |
| No | none | 21.1% | 17.4% | -0.217 / -0.256 / -0.192 / -0.098 |

Source: `reports/2026-12-07_december/maker/report.md`, maker labels (1-share probe each minute, all
170 days).

In the probe population, filled No bids are adversely selected at every horizon under both queue
rules. The model's own fills have positive mean markouts on both sides (for example, No fills in the
10-day window: +0.097¢ at 1 minute and +1.179¢ at 60 minutes). The model's losses therefore come
from a small number of large stop-outs and closing sales, not from a consistently adverse fill
price.

![December maker equity, proportional cancels](reports/2026-12-07_december/maker/equity_proportional.png)

*December maker model, walk-forward equity (`reports/2026-12-07_december/maker/equity_proportional.png`).
Most of the loss falls on two dates: around the turn of May to June, and in early November.*

#### 8.3.5 Combined chooser (10-day window, proportional cancels)

| Target | Taker only | Maker only | Combined | Combined peak capital | Oracle: taker / maker / combined | Oracle combined return on peak |
|---|---|---|---|---|---|---|
| 0.25¢ | -$5.26 | -$244.97 | -$247.44 | $399.88 | +$33.83 / +$53.90 / +$65.21 | 15.7% |
| 0.5¢ | -$4.09 | -$239.58 | -$240.88 | $399.88 | +$44.51 / +$89.84 / +$111.86 | 27.0% |
| 1¢ | -$9.13 | -$233.53 | -$234.84 | $399.88 | +$67.38 / +$157.13 / +$194.04 | 47.1% |

Source: `reports/2026-12-07_december/combined/report.md`.

The combined chooser loses slightly more than the maker alone at every target. With perfect
foresight it beats both components, earning +$194.04 on 159 lots over 37 days with $411.60 peak
capital.

#### 8.3.6 Move regression

| Horizon | Best model cell | Worst model cell | Oracle, 1¢ margin (10 / 20 / 30-day) |
|---|---|---|---|
| 15 min | -$0.71 (10-day, calibrated, 1¢, 1 lot) | -$1,539.57 (10-day, raw, 0¢, 1,938 lots) | +$52.38 / +$34.27 / +$56.08 |
| 30 min | $0.00 (20 and 30-day, calibrated, 1¢; and 30-day, calibrated, 0¢: no trades) | -$741.00 (10-day, raw, 0¢) | +$82.31 / +$65.41 / +$84.14 |
| 60 min | +$2.57 (20-day, calibrated, 1¢, 1 lot) | -$802.96 (10-day, raw, 0¢) | +$43.11 / +$20.75 / +$39.47 |

Source: `reports/2026-12-07_december/move/report.md`.

Raw predictions trade often and lose heavily, with P&L per share of -1.16¢ to -3.96¢ and win rates
of 0.0% to 5.1%. Calibrated predictions rarely clear the cost. With a 0¢ margin and 60-minute
horizon, the oracle itself loses money (-$20.21, -$39.06 and -$20.33). With no margin, the oracle also
takes entries whose expected gain barely exceeds the cost, and stops close 6% to 7% of its lots.

#### 8.3.7 Discrimination

| Model | Statistic | 10-day | 20-day | 30-day |
|---|---|---|---|---|
| Taker 1¢, Yes | pooled AUC | 0.466 | 0.463 | 0.465 |
| Taker 1¢, No | pooled AUC | 0.480 | 0.483 | 0.490 |
| Taker 1¢, Yes | minutes at p_cal ≥ 0.6 / precision | 566 / 0.0% | 594 / 0.0% | 1,086 / 0.0% |
| Taker 1¢, No | minutes at p_cal ≥ 0.6 / precision | 51 / 0.0% | 8 / 0.0% | 127 / 0.0% |
| Taker 1¢, Yes | Brier vs base-rate Brier | 0.0371 vs 0.0229 | 0.0413 vs 0.0217 | 0.0461 vs 0.0207 |
| Maker, proportional (Yes / No) | AUC, filled probes | 0.545 / 0.564 | 0.553 / 0.549 | 0.578 / 0.576 |
| Maker, worst case (Yes / No) | AUC, filled probes | 0.519 / 0.593 | 0.551 / 0.588 | 0.555 / 0.579 |

Sources: `reports/2026-12-07_december/taker/report.md`, `reports/2026-12-07_december/maker/report.md`.

Other targets (10-day window): taker Yes AUC 0.615 at 0.25¢ and 0.630 at 0.5¢. No AUC 0.515 at both
(`reports/2026-12-07_december/combined/report.md`). The Brier score of the maker model is worse than
the base rate in every cell (for example 0.2427 against 0.1698 for Yes, proportional, 10-day).

**Ranking check** (10-day window, 57,038 test minutes, ranked by raw score):

| Target | Outcome | Base rate | Top 1% | Top 5% | Top 10% | Days with a win |
|---|---|---|---|---|---|---|
| 1¢ | Yes | 2.3% | 13.3% | 12.7% | 10.0% | 7 |
| 1¢ | No | 0.6% | 0.2% | 1.5% | 0.8% | 5 |
| 2¢ | Yes | 1.5% | 31.1% | 8.3% | 4.2% | 5 |
| 2¢ | No | 0.5% | 1.4% | 1.5% | 0.8% | 5 |
| 3¢ | Yes | 1.1% | 0.0% | 0.0% | 0.0% | 3 |
| 3¢ | No | 0.4% | 5.3% | 1.6% | 0.9% | 4 |

Source: `reports/2026-12-07_december/thresholds/report.md`.

For Yes at 1¢ and 2¢, the minutes with the highest raw scores do win more often than the base rate.
The top decile for Yes at 1¢ wins 10.0% of the time against a base rate of 2.3%. This does not
translate into trades. The pooled AUC stays below 0.5, every calibrated entry signal at
p_cal ≥ 0.6 has 0.0% precision, and all winning minutes fall on 3 to 7 days. The most likely reading,
which has not been tested, is that the raw score partly identifies volatile days rather than
profitable minutes within them. Even the enriched top decile (10.0%) is far below the 87% win rate a
1¢ / 6¢ trade needs.

**Move regression:** across the 18 cells, the pooled correlation is -0.002 to 0.087 and the
Spearman correlation is -0.019 to 0.060. `R2 vs zero` is negative everywhere (-0.034 to -14.481),
and the sign-hit rate is 48.0% to 53.6% (`reports/2026-12-07_december/move/report.md`).

#### 8.3.8 Perfect-foresight taker sweep, all 170 days

| Target (¢) | Stop (¢) | Days with a winning minute | Net P&L | Lots | Hit rate | Peak capital | Return on peak | Best day |
|---|---|---|---|---|---|---|---|---|
| 0.5 | 3 | 16 | +$63.07 | 304 | 100% | $351 | 18.0% | 2026-11-05 +$24 |
| 0.5 | 6 | 16 | +$50.25 | 305 | 100% | $403 | 12.5% | 2026-11-05 +$21 |
| 1 | 3 | 11 | +$75.90 | 198 | 99% | $351 | 21.6% | 2026-11-05 +$22 |
| 1 | 6 | 11 | +$75.36 | 189 | 99% | $403 | 18.7% | 2026-11-05 +$19 |
| 2 | 3 | 7 | +$95.18 | 117 | 100% | $351 | 27.1% | 2026-11-05 +$42 |
| 2 | 6 | 7 | +$96.14 | 114 | 100% | $403 | 23.9% | 2026-11-05 +$41 |
| 3 | 3 | 4 | +$74.55 | 74 | 100% | $351 | 21.2% | 2026-11-05 +$42 |
| 3 | 6 | 4 | +$76.94 | 73 | 100% | $403 | 19.1% | 2026-11-05 +$45 |

Source: `reports/2026-12-07_december/oracle_sweep.md`. This file is identical to the local
`data_dec/reports/oracle_sweep.md`.

### 8.4 Discrepancies between sources

Where sources disagree, the numbers above follow the repo report that contains the underlying
table. The disagreements found are:

| Claim | Where | What the underlying report shows |
|---|---|---|
| "its top-ranked minutes win no more often than average" | `reports/2026-12-07_december/README.md` | Top 10% Yes at 1¢: 10.0% against a 2.3% base rate. The claim holds for 3¢ Yes, roughly for the No side, and for the calibrated entry threshold (0.0% precision) (`thresholds/report.md`, `taker/report.md`). |
| Oracle sweep "+$76 at 1c (annual Sharpe 3.2)" | `reports/2026-12-07_december/README.md` | `oracle_sweep.md` has no Sharpe column. The closest figure is the taker oracle's 3.12 on the 10-day test days (`taker/report.md`). |
| Taker AUC "0.47 to 0.63" | `reports/2026-12-07_december/README.md` | Pooled AUC is 0.463 to 0.490 at the 1¢ target. 0.615 and 0.630 are Yes at 0.25¢ and 0.5¢ (`combined/report.md`). |
| Maker "average loss ($13 to $15) … average win ($2 to $2.50)" | `reports/2026-12-07_december/README.md` | This holds for the proportional cancel rule only. Under the worst-case rule, losses are $17.04 to $18.73 and wins $2.95 to $3.32. |
| June move correlation "between -0.07 and +0.04" | summary of `reports/2026-12-06_move_run/report.md` | The fit table in the same report reaches -0.111 (60 min, 30-day, calibrated). |
| Book source "Predexon trade-triggered snapshots" | headers of `2026-12-06_pmdata_run/report.md` and `2026-12-06_target1c_run/report.md` | `2026-12-06_pmdata_run/book_sources.csv` shows pmdata books on trading days 2026-09-22 to 2026-11-13 and Predexon books on weekends and on 2026-11-16 to 2026-12-04. The header is stale; both runs are mixed-source and superseded. |
| "Data coverage" appendix (Predexon snapshots, Sep 22 to Dec 4) | `2026-12-06_pmdata_only_run/report.md` | That appendix is left over from the Predexon period and does not describe the pmdata books used in the run. Its `book_sources.csv` shows 39 pmdata trading days and 16 partial weekend days. |

---

## 9. Discussion, limitations and threats to validity

### 9.1 Why the models fail

1. **The cost is larger than the typical move.** On the June market a round trip costs about 3 to
   5¢. The mean absolute Yes midpoint move is 0.09¢ over 15 minutes and 0.26¢ over 60 minutes, and
   the midpoint does not move at all in 87% to 94% of minutes (Section 8.2.1). On the December
   market the spread is narrower (median 0.9¢), but the median daily high-low range is only 0.6¢,
   and 110 of 170 days never move 1¢ (Section 8.3.1). A minute-level rule has to wait for the rare
   jump days, and on all other days it can only pay the spread and fees.
2. **The payoff is asymmetric and needs near-certainty.** A 1¢ target against a 6¢ stop needs a win
   rate of about 87% to 88% (Section 7.4). The label base rate is 0.4% to 2.5%. No model
   configuration with more than one lot exceeds a 50.0% win rate. The highest are 50.0% (June
   threshold sweep, on 2 days) and 47.1% (December maker) (Sections 8.2.2, 8.3.3 and 8.3.4). Wider targets lower the break-even rate to
   about 68% to 70% at 3¢, but they also reduce the number of winning minutes (4 winning days out of
   170 at 3¢; Section 8.3.8).
3. **There is no usable discriminative signal.** Pooled taker AUC is below 0.5 on both markets at
   the 1¢ target. Calibrated probabilities at or above the entry threshold had 0.0% precision on all
   1,086 Yes minutes in the December 30-day window. Correlations from the move regression are at
   most 0.087, and `R2 vs zero` is negative in every cell. The maker model's AUC of 0.52 to 0.59 on
   the December market is the strongest signal found, but its Brier score is worse than the base
   rate and it cannot lift the win rate from about 40% to 87%.
4. **Maker fills are adversely selected, and the losses are in the tail.** On the June market a
   filled Yes probe has a negative markout at every horizon. On the December market a filled No
   probe has a negative markout at every horizon under both queue rules (Sections 8.2.4 and 8.3.4).
   The December maker model's average loss ($13.08 to $18.73) is five to seven times its average win
   ($2.15 to $3.32). A few stop-outs and closing sales, mainly around the turn of May to June
   and in early November, account for most of the loss.
5. **Wins are concentrated in time.** Most perfect-foresight profit comes from one day (2026-11-05)
   or a handful of days. A model trained on rolling 10 to 30-day windows sees one or two such days
   per window at most, which is too few positive examples to learn from.

### 9.2 What would need to be true for an edge

- **Event-level foresight, not minute-level timing.** Taker profit with perfect foresight exists
  only on 4 to 16 days out of 170 (Section 8.3.8). A useful model would need to identify those days,
  such as 2026-11-05, before or early in the session. On the December market the raw ranking score
  shows weak enrichment of winning minutes on such days (Section 8.3.7). That observation is the
  only lead that justifies further testing.
- **A cheaper way in.** Resting orders pay no fee, and the December maker ceiling is +$157.13 at a
  400-share cap. To realise it, a model would have to avoid the probes that are adversely selected.
  In the December probe population those are the No-side fills.
- **Capacity sets the ceiling.** Even with perfect foresight, the best ceiling is +$194.04 on
  $411.60 of peak capital over 158 test days (December combined). On the June market it is at most
  +$53.49 over 39 days. A strategy that captured a large share of these ceilings would still earn
  tens to low hundreds of dollars a year at the depth these books offer, before any model error.

### 9.3 Threats to validity

| Threat | Direction of bias | Notes |
|---|---|---|
| No book mirrored from the Yes book | Unknown | pmdata provides the Yes book. The No book is derived as its mirror (Section 2). Real No-side liquidity may differ. |
| Carry-forward book at the start of each December day | Small | `scripts/load_pmdata.py --carry-book` seeds each day with the previous close's book (Section 2). |
| Own orders do not move the real book | Optimistic | Taker buys deplete the displayed ask until the next update. Maker orders never change the book (Section 6). |
| Fixed 500 ms latency, fill fraction 1.0 | Optimistic | December taker losses shrink at lower fill fractions, so this assumption does not create the losses (Section 8.3.2). |
| Oracle is not a strict bound | Either | See Section 7.2. The June maker and combined oracles are negative. |
| Few positive days, autocorrelated minutes | Inflates apparent precision of statistics | See Section 7.5. No confidence intervals are reported. |
| Sequential model search, about 110 configurations per market | Optimistic for any positive result | No positive result survives (Section 7.5). |
| Two markets on one theme, one period | Limits generality | Both samples end on 2026-11-13. ANT listed on 2026-11-19, after the sample. |
| Stale report headers and coverage appendix | Documentation only | See Section 8.4. The numbers used here come from the tables, not the headers. |

### 9.4 Next steps

1. Test day-level prediction directly: predict the daily high-low range or a jump-day flag from
   pre-market and opening equity moves, and evaluate it with day-level AUC and day-level confidence
   intervals.
2. Add bootstrap confidence intervals over test days (block bootstrap by day) to the AUC and P&L
   metrics in `src/pmedge/report/metrics.py`.
3. Extend the June sample as pmdata releases more days (`scripts/load_pmdata.py`), and rerun the
   full suite. With only 7 test days in the June 30-day window, conclusions about window length are
   not yet possible.
4. Investigate the December No-side maker adverse selection: condition on order-book imbalance and
   recent trades, and filter probes rather than size them by Kelly.
5. Fix the report header and the stale coverage appendix (Section 8.4), so that every run states its
   book source from `book_sources.csv`.

---

## 10. Reproducing the results

The environment uses `uv` and Python 3.12 (`pyproject.toml`, `uv.lock`). Credentials are read from
`.env` (template: `.env.example`): `ALPACA_API_KEY`, `ALPACA_SECRET_KEY` and `PMDATA_API_KEY`.
Scripts write their outputs to `<data root>/runs/<run_id>/report.md`, or to
`<data root>/reports/oracle_sweep.md` for the oracle sweep. The `reports/` folders are copies of
those outputs. Run only one Alpaca loader at a time, because the free plan's rate limit is shared
across processes.

```powershell
uv sync

# ---------- June 2027 market (config/default.yaml, data root data/) ----------
uv run python scripts/load_history.py --start 2026-09-22 --end 2026-11-13
uv run python scripts/load_pmdata.py  --start 2026-09-22 --end 2026-11-13
# taker: features, labels, walk-forward 10/20/30, backtests, report
uv run python scripts/run_all.py --start 2026-09-22 --end 2026-11-13 --run-id 2026-12-06_pmdata_only_run
uv run python scripts/oracle_sweep.py --start 2026-09-22 --end 2026-11-13
uv run python scripts/threshold_sweep.py --run-id 2026-12-06_threshold_sweep
uv run python scripts/build_maker_labels.py
uv run python scripts/run_maker.py --run-id 2026-12-06_maker_run
uv run python scripts/run_combined.py --run-id 2026-12-06_combined_run
uv run python scripts/run_move.py --start 2026-09-22 --end 2026-11-13
uv run python scripts/run_move.py --start 2026-09-22 --end 2026-11-13 --clip 0.02   # report_clip2c.md

# ---------- December 2026 market (config/december.yaml, data root data_dec/) ----------
$C = "config/december.yaml"
uv run python scripts/load_history.py --config $C --start 2026-03-16 --end 2026-11-13
uv run python scripts/load_pmdata.py  --config $C --start 2026-03-15 --end 2026-11-14 --carry-book
uv run python scripts/run_all.py         --config $C --run-id dec_taker
uv run python scripts/oracle_sweep.py    --config $C --start 2026-03-16 --end 2026-11-13 --targets 0.005 0.01 0.02 0.03 --stops 0.03 0.06
uv run python scripts/threshold_sweep.py --config $C --run-id dec_thresholds
uv run python scripts/build_maker_labels.py --config $C
uv run python scripts/run_maker.py       --config $C --run-id dec_maker
uv run python scripts/run_combined.py    --config $C --run-id dec_combined
uv run python scripts/run_move.py        --config $C --data-root data_dec --run-id dec_move
```

Notes:

- `run_all.py` defaults its start and end dates to `data.history_start` and `data.history_end` in
  the config. Days without both books and stock data are skipped.
- pmdata releases each day about 21 days after it ends. Rerunning `load_pmdata.py` with a later
  `--end` extends the sample, but it changes the walk-forward test sets and therefore every number
  above.
- The run IDs for the December market match the folders in `data_dec/runs/`. The June move run was
  produced in a separate worktree, and its run ID is not recorded. The commands above reproduce its
  settings, which are the `run_move.py` defaults plus the stated dates.
- Tests: `uv run pytest`.

---

## Appendix: report index

All paths are relative to the repository root. "Book source" is taken from each report's
`book_sources.csv` or header. Where the two disagree, `book_sources.csv` is used (see Section 8.4).

| Path | Date | Market | Book source | Contents | Status |
|---|---|---|---|---|---|
| `reports/README.md` | 2026-12-07 | both | n/a | Index of current and superseded reports | Current |
| `reports/2026-12-06_first_run/` (`report.md`, `results.json`, `config.json`, `equity.png`, `calibration_w{10,20,30}.png`) | 2026-12-06 | June | Predexon trade-triggered snapshots, 2026-09-22 to 2026-12-04, 53 days | First full taker run, 3¢ target. 0 trades, oracle -$14.94. Includes a Predexon coverage appendix. | **Superseded** (Predexon data removed) |
| `reports/2026-12-06_pmdata_run/` (`report.md`, `results.json`, `config.json`, `book_sources.csv`, `equity.png`, `calibration_w*.png`) | 2026-12-06 | June | Mixed: pmdata on trading days to 2026-11-13, Predexon on weekends and 2026-11-16 to 2026-12-04 (header says Predexon) | Taker run, 3¢ target, 53 days. 0 trades, oracle -$16.37. | **Superseded** |
| `reports/2026-12-06_target1c_run/` (`report.md`, `results.json`, `config.json`, `equity.png`, `calibration_w*.png`) | 2026-12-06 | June | Same 53-day mixed set as `pmdata_run` (header says Predexon; no `book_sources.csv`) | Taker run, 1¢ target. 0 trades, oracle -$69.43. | **Superseded** |
| `reports/2026-12-06_oracle_sweep.md` | 2026-12-06 | June | Same 53-day mixed set | Taker oracle sweep, targets 1 to 3¢ × stops 3 to 10¢. -$96.52 to +$3.26. | **Superseded** |
| `reports/2026-12-06_pmdata_only_run/` (`report.md`, `results.json`, `config.json`, `book_sources.csv`, `equity.png`, `calibration_w*.png`) | 2026-12-06 | June | pmdata only, 39 trading days, 2026-09-22 to 2026-11-13 | Taker walk-forward (10/20/30), 1¢ target, fill-fraction and book-age checks, oracle. Its coverage appendix is stale (Section 8.4). | Current |
| `reports/2026-12-06_oracle_sweep_pmdata_only.md` | 2026-12-06 | June | pmdata only, 39 days | Taker oracle sweep, 9 target × stop cells. -$0.51 to +$53.49. | Current |
| `reports/2026-12-06_threshold_sweep/report.md` | 2026-12-06 | June | pmdata only | Fixed-size taker sweep, thresholds 0.05 to 0.6, targets 1 to 3¢, ranking check | Current |
| `reports/2026-12-06_maker_run/` (`report.md`, `results.json`, `config.json`, `equity_proportional.png`, `equity_none.png`) | 2026-12-06 | June | pmdata only | Maker backtest, both cancel rules, oracle by size, markouts | Current |
| `reports/2026-12-06_combined_run/` (`report.md`, `results.json`, `results.csv`, `config.json`) | 2026-12-06 | June | pmdata only | Taker vs maker vs combined at 0.25¢, 0.5¢ and 1¢, model and oracle, peak capital | Current |
| `reports/2026-12-06_move_run/report.md`, `results.json`, `folds.csv` | 2026-12-06 | June | pmdata only | Midpoint-move regression, 15/30/60 min, fit statistics, backtests, oracle | Current |
| `reports/2026-12-06_move_run/report_clip2c.md` | 2026-12-06 | June | pmdata only | The same experiment with training targets clipped at 2¢ (robustness check) | Current (supplementary) |
| `reports/2026-12-07_december/README.md` | 2026-12-07 | December | pmdata only, 170 days | Summary of every December model, plus microstructure statistics (price range, spread, daily ranges) not repeated elsewhere | Current (see Section 8.4 for corrections) |
| `reports/2026-12-07_december/taker/` (`report.md`, `results.json`, `equity.png`, `calibration_w*.png`) | 2026-12-07 | December | pmdata only | Taker walk-forward 10/20/30, fill-fraction and book-age checks, oracle | Current |
| `reports/2026-12-07_december/thresholds/report.md` | 2026-12-07 | December | pmdata only | Fixed-size taker threshold sweep, ranking check | Current |
| `reports/2026-12-07_december/maker/` (`report.md`, `results.json`, `equity_proportional.png`, `equity_none.png`) | 2026-12-07 | December | pmdata only | Maker backtest, both cancel rules, oracle by size, markouts | Current |
| `reports/2026-12-07_december/combined/` (`report.md`, `results.json`, `results.csv`) | 2026-12-07 | December | pmdata only | Taker vs maker vs combined at 0.25¢, 0.5¢ and 1¢ | Current |
| `reports/2026-12-07_december/move/` (`report.md`, `results.json`) | 2026-12-07 | December | pmdata only | Midpoint-move regression, fit statistics, backtests, oracle | Current |
| `reports/2026-12-07_december/oracle_sweep.md` | 2026-12-07 | December | pmdata only, 170 days | Taker oracle sweep, targets 0.5 to 3¢ × stops 3 and 6¢. +$50.25 to +$96.14. | Current |

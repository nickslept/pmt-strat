# pmedge (pmt-strat)

Research backtest: do chip-stock moves give a tradable edge on Polymarket's
"AI bubble burst by June 30, 2027?" market? Design and build plan live in `docs/`.
No live trading.

## Setup

```powershell
python -m pip install --user uv
uv sync
copy .env.example .env   # then fill in ALPACA_API_KEY, ALPACA_SECRET_KEY, PREDEXON_API_KEY
uv run pytest
```

Settings: `config/default.yaml` (unknown keys are rejected). Data goes to `data/` (git-ignored):
`data/parquet/<table>/<YYYY-MM-DD>.parquet`, one file per ET trading day; schemas in `src/pmedge/schemas.py`.

## Layout

- `src/pmedge/config.py, schemas.py, timeutil.py, fees.py` shared spec (W0)
- `src/pmedge/store/` Parquet IO and `BookReplay.at(ts, outcome)` (W3)
- `src/pmedge/data/` historical loaders (Predexon, Polymarket trades, Alpaca IEX)
- `src/pmedge/record/` live recorder
- `features/`, `labels/`, `model/`, `backtest/`, `report/` W4 to W8
- `scripts/` command-line entry points

## Live recorder

One process records Polymarket's market channel (Yes and No books, trades) and Alpaca's IEX stream
(quotes for the 18 symbols, trades for the first 12) into hourly raw JSONL, keeps Windows awake, and prints a
status line every 60 s. Start it from the repo folder in PowerShell (it restarts itself if it crashes):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start_recorder.ps1
```

- Raw: `data/raw/polymarket/YYYY-MM-DD/HH.jsonl`, `data/raw/alpaca/...` (UTC date/hour), gaps in
  `data/raw/gaps.jsonl`; log in `data/logs/recorder.log`. Stop with Ctrl+C.
- Healthy status line: `STATUS 10:31:00 ET | polymarket connected, 40 msg/min, Yes bid 0.480 / ask 0.490 (trusted),
  last book update 3s ago, REST checks ok=24 diff=0 err=0 | alpaca subscribed, 900 msg/min, last data 0s ago`.
- Only one recorder can run per data folder (a second one exits). Alpaca's free plan allows one stream
  connection: "CONNECTION LIMIT EXCEEDED" means another program uses the same keys.
- After the day: `uv run python scripts/compact.py --date 2026-12-07` writes `pm_book_live`, `pm_rest_books`,
  `pm_trades_live`, `alpaca_quotes_live`, `alpaca_trades_live`, `gaps` under `data/parquet/` and checks the
  rebuilt book against every REST snapshot (`data/reports/compact_check_<date>.md`).
- Then `uv run python scripts/compare_live_predexon.py --date 2026-12-07` writes
  `data/reports/live_vs_predexon_2026-12-07.md` (flags `--live-table`, `--predexon-table`, `--trades-table`).
- Short test run into a separate folder: `uv run python scripts/record_live.py --root data/raw_check --duration-s 300`.

## Historical data

Loaders live in `src/pmedge/data/` (`predexon.py`, `pm_trades.py`, `alpaca_hist.py`); keys come from `.env`.

```powershell
uv run python scripts/load_history.py --start 2026-09-22 --end 2026-12-04   # all steps
uv run python scripts/load_history.py --start 2026-12-07 --end 2026-12-07   # add a day later
uv run python scripts/load_history.py --only predexon,trades                 # subset: daily,trades,predexon,alpaca
uv run python scripts/check_coverage.py --start 2026-09-22 --end 2026-12-04  # writes data/reports/coverage.md
```

- `pm_book_events/<date>`: Predexon `GET https://api.predexon.com/v2/polymarket/orderbooks` (token_id,
  start_time/end_time in ms, `pagination_key`; header `x-api-key`; ~1 req/s). One row per price level of each
  full snapshot (`event=snapshot`, `ts_exch = ts_recv` = snapshot time). Every ET calendar date is written,
  weekends and holidays included. Raw responses are cached in `data/raw/predexon/<date>/<yes|no>.json`.
  Snapshots are trade-triggered: the book is only seen when someone trades.
- `pm_trades/<date>`: `GET https://data-api.polymarket.com/v2/trades?condition=<id>&limit=1000&cursor=...`.
  `taker_side` is the API's `side`; timestamps are whole seconds (block time). Raw dump in `data/raw/pm_trades/`.
- `alpaca_mid_1m/<date>` (trading days): IEX quotes, last valid quote (bid>0, ask>0, ask>=bid) at or before
  each minute 09:30..close. The full IEX stream is too big, so each minute is sampled with one multi-symbol
  request for the 2 s before it; sparse symbols are streamed for the whole day from 09:25; leftover minutes get a
  single desc query. About 4 minutes per day at 185 calls/min. Existing days are skipped (`--force` rebuilds).
- `data/reference/daily_bars.parquet`: split-adjusted daily bars from 2015 (feed sip, iex fallback), and
  `data/reference/ath.csv` (ATH close, date, threshold drop and price) as of the last bar.

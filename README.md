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

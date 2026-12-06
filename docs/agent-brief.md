# Shared brief for every workstream agent

Repo: `C:\Users\nslep\Desktop\VS Code Projects\pmt-strat` (Windows; Git Bash and PowerShell available).
Package `pmedge` under `src/pmedge`. Run everything through uv:
`/c/Users/nslep/AppData/Roaming/Python/Python314/Scripts/uv.exe run ...` (uv is not on PATH; in PowerShell use
`C:\Users\nslep\AppData\Roaming\Python\Python314\Scripts\uv.exe`). Python 3.12 venv already synced.

Read first: `docs/design.md` (trading/modeling decisions, source of truth), `docs/build-plan.md`
("Deadline plan" section wins over the rest), and the shared modules:
`src/pmedge/config.py` (Settings, load_settings, secret), `schemas.py` (Arrow schemas), `timeutil.py`
(UTC ns, ET, trading calendar, session_times / session_from_cfg), `fees.py` (taker_fee, target_bid),
`store/io.py` (write_day/read_days/reference_path), `store/book.py` (BookReplay.at(ts, outcome) -> Book).

Hard rules
- Do not change trading or modeling decisions. If something in the docs is unclear or wrong, make the
  most reasonable reading, write it down in your final report under "Assumptions", and keep going.
- Do NOT edit shared modules (config.py, schemas.py, timeutil.py, fees.py, store/io.py, store/book.py,
  config/default.yaml, pyproject.toml, uv.lock, tests/conftest.py, tests/fixtures/*). If you need a change
  there (a new config key, a schema column, a dependency), put the exact proposed diff in your final report
  and work around it locally (e.g. a module-level default) in the meantime.
- Only create/edit the files listed as yours. Other agents are working in the same folder at the same time.
- Secrets (ALPACA_API_KEY, ALPACA_SECRET_KEY, PREDEXON_API_KEY) come from `.env` via `pmedge.config.secret()`.
  Never print, log, echo or commit them; never `cat .env`.
- No orders, no Polymarket trading credentials, ever.
- Timestamps: UTC nanoseconds int64 inside code; ET only at edges. Use zoneinfo via timeutil.
- No peeking: anything computed for time t uses only rows with ts_recv <= t.
- Tests are offline (conftest blocks sockets) and live in `tests/test_<yours>.py`. Use the fixture day
  (2026-11-18, `tests/fixtures/data`) or small in-test frames.
- Before finishing: `uv run ruff check --fix <your files>`, `uv run ruff format <your files>`, `uv run pytest`
  all clean. Do not git commit, push or create branches: the lead commits your files.
- Data goes under `data/` (git-ignored): `data/parquet/<table>/<YYYY-MM-DD>.parquet` per ET trading day,
  reference tables at `data/reference/<name>.parquet`, run outputs under `data/runs/<run_id>/`.

Final report (your last message): files created, how to run, test results, Assumptions, proposed shared-module
diffs, open issues. Keep it under 400 words.

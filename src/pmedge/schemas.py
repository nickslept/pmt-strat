"""Arrow schemas for every stored table. All timestamps are UTC nanoseconds (int64)."""

from __future__ import annotations

import pyarrow as pa

i64, f64, s, i8 = pa.int64(), pa.float64(), pa.string(), pa.int8()

RAW = pa.schema([("ts_recv", i64), ("source", s), ("channel", s), ("payload", s)])

ALPACA_QUOTES = pa.schema(
    [
        ("ts_exch", i64),
        ("ts_recv", i64),
        ("symbol", s),
        ("bid_px", f64),
        ("bid_sz", f64),
        ("ask_px", f64),
        ("ask_sz", f64),
    ]
)
ALPACA_TRADES = pa.schema(
    [("ts_exch", i64), ("ts_recv", i64), ("symbol", s), ("px", f64), ("sz", f64), ("conditions", s)]
)
# Deadline build: IEX midpoint sampled at each minute (last quote at or before ts).
ALPACA_MID_1M = pa.schema(
    [("ts", i64), ("symbol", s), ("bid_px", f64), ("ask_px", f64), ("mid", f64), ("quote_ts", i64)]
)
# Daily bars (split-adjusted) for previous close and all-time-high closes.
ALPACA_DAILY = pa.schema(
    [
        ("date", pa.date32()),
        ("symbol", s),
        ("open", f64),
        ("high", f64),
        ("low", f64),
        ("close", f64),
        ("volume", f64),
    ]
)
# One row per price level. A full snapshot is all rows sharing (ts_exch, asset_id) with event="snapshot".
PM_BOOK_EVENTS = pa.schema(
    [
        ("ts_exch", i64),
        ("ts_recv", i64),
        ("asset_id", s),
        ("outcome", s),  # outcome: yes | no
        ("event", s),  # snapshot | change
        ("side", s),  # bid | ask
        ("price", f64),
        ("size", f64),
    ]
)
PM_TRADES = pa.schema(
    [
        ("ts_exch", i64),
        ("ts_recv", i64),
        ("asset_id", s),
        ("outcome", s),
        ("price", f64),
        ("size", f64),
        ("taker_side", s),
    ]
)
GAPS = pa.schema([("source", s), ("start_ts", i64), ("end_ts", i64), ("reason", s)])
# features: ts + one float column per feature + is_valid; columns vary, so only the fixed part is declared.
FEATURES_FIXED = pa.schema([("ts", i64), ("is_valid", pa.bool_())])
LABELS = pa.schema(
    [
        ("ts", i64),
        ("outcome", s),
        ("entry_px", f64),
        ("entry_sz", f64),
        ("target_px", f64),
        ("stop_px", f64),
        ("label", i8),
        ("exit_ts", i64),
        ("exit_reason", s),
        ("book_age_s", f64),
    ]
)
PREDICTIONS = pa.schema(
    [("ts", i64), ("outcome", s), ("p_raw", f64), ("p_cal", f64), ("model_id", s), ("fold_id", s)]
)
TRADE_LOG = pa.schema(
    [
        ("lot_id", i64),
        ("outcome", s),
        ("entry_ts", i64),
        ("entry_px", f64),
        ("shares", f64),
        ("entry_fee", f64),
        ("exit_ts", i64),
        ("exit_px", f64),
        ("exit_fee", f64),
        ("exit_reason", s),  # take_profit | stop | eod_merge | eod_sell
        ("pnl", f64),
        ("entry_book_age_s", f64),
        ("p_cal", f64),
    ]
)
EQUITY_DAILY = pa.schema(
    [("date", pa.date32()), ("pnl", f64), ("equity", f64), ("exposure", f64), ("n_trades", i64)]
)

TABLES: dict[str, pa.Schema] = {
    "alpaca_quotes": ALPACA_QUOTES,
    "alpaca_trades": ALPACA_TRADES,
    "alpaca_mid_1m": ALPACA_MID_1M,
    "alpaca_daily": ALPACA_DAILY,
    "pm_book_events": PM_BOOK_EVENTS,
    "pm_trades": PM_TRADES,
    "gaps": GAPS,
    "labels": LABELS,
    "predictions": PREDICTIONS,
    "trade_log": TRADE_LOG,
    "equity_daily": EQUITY_DAILY,
}


def conform(table: pa.Table, schema: pa.Schema) -> pa.Table:
    """Select and cast columns to the schema, in order. Raises if a column is missing."""
    missing = [f.name for f in schema if f.name not in table.column_names]
    if missing:
        raise ValueError(f"missing columns {missing}")
    return table.select(schema.names).cast(schema)

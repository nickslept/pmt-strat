"""Polymarket trades from the Data API v2 -> pm_trades (one file per ET calendar date).

Endpoint: GET https://data-api.polymarket.com/v2/trades?condition=<condition_id>&limit=1000[&cursor=<next_cursor>]
Response: {"data": [{proxy_wallet, side BUY|SELL, token_id, condition_id, size, price, timestamp (s),
           outcome Yes|No, outcome_index, transaction_hash, ...}], "pagination": {has_more, next_cursor, ...}}
Newest first. No key needed. The raw pages are written to data/raw/pm_trades/<fetch-date>.json for reference.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import httpx
import polars as pl

from pmedge.data.predexon import RateLimiter, get_json
from pmedge.schemas import PM_TRADES
from pmedge.timeutil import ET, NS

BASE_URL = "https://data-api.polymarket.com/v2/trades"
PAGE_LIMIT = 1000


def fetch_trades(client: httpx.Client, condition_id: str, limiter: RateLimiter | None = None) -> list[dict]:
    out: list[dict] = []
    cursor = None
    seen: set[str] = set()
    while True:
        params: dict = {"condition": condition_id, "limit": PAGE_LIMIT}
        if cursor:
            params["cursor"] = cursor
        j = get_json(client, BASE_URL, params, limiter)
        out.extend(j.get("data") or [])
        pg = j.get("pagination") or {}
        cursor = pg.get("next_cursor")
        if not pg.get("has_more") or not cursor or cursor in seen:
            break
        seen.add(cursor)
    return out


def _outcome(rec: dict, yes_token: str, no_token: str) -> str:
    tok = str(rec.get("token_id") or rec.get("asset") or "")
    if tok == yes_token:
        return "yes"
    if tok == no_token:
        return "no"
    oc = str(rec.get("outcome", "")).strip().lower()
    if oc in ("yes", "no"):
        return oc
    raise ValueError(f"cannot map outcome for token {tok!r} / {rec.get('outcome')!r}")


def parse_trades(records: list[dict], yes_token: str, no_token: str) -> pl.DataFrame:
    """PM_TRADES rows plus a helper column et_date. Exact duplicate fills are dropped."""
    rows = []
    seen = set()
    for r in records:
        key = (
            r.get("transaction_hash"),
            r.get("proxy_wallet"),
            r.get("token_id"),
            r.get("side"),
            r.get("price"),
            r.get("size"),
            r.get("timestamp"),
        )
        if key in seen:
            continue
        seen.add(key)
        ts = int(r["timestamp"]) * NS
        side = str(r["side"]).strip().lower()
        if side not in ("buy", "sell"):
            raise ValueError(f"unexpected side {r['side']!r}")
        rows.append(
            {
                "ts_exch": ts,
                "ts_recv": ts,
                "asset_id": str(r.get("token_id") or r.get("asset")),
                "outcome": _outcome(r, yes_token, no_token),
                "price": float(r["price"]),
                "size": float(r["size"]),
                "taker_side": side,
            }
        )
    if not rows:
        return pl.from_arrow(PM_TRADES.empty_table()).with_columns(pl.lit(None, pl.Date).alias("et_date"))
    df = pl.DataFrame(rows).cast(
        {"ts_exch": pl.Int64, "ts_recv": pl.Int64, "price": pl.Float64, "size": pl.Float64}
    )
    df = df.with_columns(
        pl.from_epoch(pl.col("ts_exch"), time_unit="ns")
        .dt.replace_time_zone("UTC")
        .dt.convert_time_zone(str(ET))
        .dt.date()
        .alias("et_date")
    )
    return df.sort(["ts_exch", "asset_id"], maintain_order=True)


def split_by_date(df: pl.DataFrame) -> dict[date, pl.DataFrame]:
    out = {}
    for (d,), part in df.group_by(["et_date"], maintain_order=True):
        out[d] = part.drop("et_date").select(PM_TRADES.names)
    return dict(sorted(out.items()))


def save_raw(records: list[dict], raw_dir: Path, tag: str) -> Path:
    p = Path(raw_dir) / f"{tag}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(records))
    return p

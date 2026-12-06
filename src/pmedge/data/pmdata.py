"""pmdata.dev historical L2 order books -> pm_book_events.

Endpoint: GET https://api.pmdata.dev/v1/polymarket/l2/<YYYY>/<MM>/<DD>/<market_slug>.parquet, header api_key.
One file per market and UTC day, released when at least 21 days old (free tier: 600 downloads). Each file holds
the Yes token's book: a full `book` row at 00:00 UTC (and on later resubscribes), then every `price_change`
(pc_side BUY = bid level, SELL = ask level, pc_size = new total size at that price, 0 = removed).

Polymarket's Yes and No books are one order book: a Yes bid at p for s shares is a No ask at 1 - p for s shares.
So the No book is derived by mirroring (checked Dec 6: 249/249 No snapshots from a second source matched within 1 s).

timestamp -> ts_exch (exchange time), local_timestamp -> ts_recv (pmdata's receive time, used for replay).
Files are cached under data/raw/pmdata/<UTC date>.parquet and never downloaded twice.
"""

from __future__ import annotations

import logging
import time
from datetime import date
from pathlib import Path

import httpx
import polars as pl

from pmedge.schemas import PM_BOOK_EVENTS
from pmedge.timeutil import ET

log = logging.getLogger(__name__)

BASE = "https://api.pmdata.dev/v1/polymarket/l2"
RELEASE_LAG_DAYS = 21


def raw_path(root: Path, utc_day: date) -> Path:
    return Path(root) / "raw" / "pmdata" / f"{utc_day.isoformat()}.parquet"


def download(
    root: Path, utc_day: date, slug: str, key: str, client: httpx.Client | None = None
) -> Path | None:
    """Download one UTC day unless cached. Returns the path, or None if not available (yet)."""
    path = raw_path(root, utc_day)
    if path.exists():
        return path
    url = f"{BASE}/{utc_day:%Y/%m/%d}/{slug}.parquet"
    own = client is None
    client = client or httpx.Client(timeout=120)
    try:
        for attempt in range(5):
            r = client.get(url, headers={"api_key": key})
            if r.status_code == 200:
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_suffix(".tmp")
                tmp.write_bytes(r.content)
                tmp.replace(path)
                return path
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(2**attempt)
                continue
            log.warning("pmdata %s: HTTP %s %s", utc_day, r.status_code, r.text[:200])
            return None
    finally:
        if own:
            client.close()
    return None


def _ns(col: str) -> pl.Expr:
    return pl.col(col).cast(pl.Datetime("us")).dt.epoch("ns")


def to_book_events(raw: pl.DataFrame, yes_token: str, no_token: str) -> pl.DataFrame:
    """pmdata rows -> PM_BOOK_EVENTS rows for both outcomes (No mirrored), sorted by ts_recv."""
    raw = raw.with_columns(_ns("timestamp").alias("ts_exch"), _ns("local_timestamp").alias("ts_recv"))
    books = raw.filter(pl.col("event_type") == "book")
    parts = []
    for side, px_col, sz_col in (("bid", "bid_prices", "bid_sizes"), ("ask", "ask_prices", "ask_sizes")):
        b = (
            books.select("ts_exch", "ts_recv", pl.col(px_col).alias("price"), pl.col(sz_col).alias("size"))
            .explode(["price", "size"])
            .drop_nulls("price")
            .with_columns(pl.lit("snapshot").alias("event"), pl.lit(side).alias("side"))
        )
        parts.append(b)
    pc = raw.filter(pl.col("event_type") == "price_change").select(
        "ts_exch",
        "ts_recv",
        pl.col("pc_price").alias("price"),
        pl.col("pc_size").alias("size"),
        pl.lit("change").alias("event"),
        pl.when(pl.col("pc_side") == "BUY").then(pl.lit("bid")).otherwise(pl.lit("ask")).alias("side"),
    )
    parts.append(pc)
    yes = pl.concat(parts, how="vertical_relaxed").with_columns(
        pl.col("price").cast(pl.Float64).round(4), pl.col("size").cast(pl.Float64)
    )
    yes = yes.with_columns(pl.lit(yes_token).alias("asset_id"), pl.lit("yes").alias("outcome"))
    no = yes.with_columns(
        (1.0 - pl.col("price")).round(4).alias("price"),
        pl.when(pl.col("side") == "bid").then(pl.lit("ask")).otherwise(pl.lit("bid")).alias("side"),
        pl.lit(no_token).alias("asset_id"),
        pl.lit("no").alias("outcome"),
    )
    out = pl.concat([yes, no]).select(PM_BOOK_EVENTS.names)
    # keep snapshot rows before change rows that arrived at the same instant
    return (
        out.with_columns((pl.col("event") == "change").cast(pl.Int8).alias("_o"))
        .sort(["ts_recv", "_o"], maintain_order=True)
        .drop("_o")
    )


def et_partitions(events: pl.DataFrame) -> dict[date, pl.DataFrame]:
    """Split events into ET calendar dates by ts_recv."""
    d = events.with_columns(
        pl.from_epoch("ts_recv", time_unit="ns")
        .dt.replace_time_zone("UTC")
        .dt.convert_time_zone(str(ET))
        .dt.date()
        .alias("_d")
    )
    return {k[0]: g.drop("_d") for k, g in d.group_by("_d", maintain_order=True)}

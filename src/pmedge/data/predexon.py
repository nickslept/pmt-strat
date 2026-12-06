"""Predexon historical Polymarket order book snapshots -> pm_book_events.

Endpoint: GET https://api.predexon.com/v2/polymarket/orderbooks
  params token_id, start_time, end_time (Unix ms), limit (<=200 documented), pagination_key (cursor)
  header x-api-key. Free plan: about 1 request/second.
Response: {"snapshots": [{asks, bids, hash, assetId, timestamp (ms), tickSize, indexedAt, market}],
           "pagination": {limit, count, pagination_key, has_more}}

Raw responses are cached per (ET calendar date, outcome) under data/raw/predexon/<date>/<outcome>.json, so reruns
do not refetch. A day is cached only once it is fully in the past.
"""

from __future__ import annotations

import json
import logging
import random
import threading
import time
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path

import httpx
import polars as pl

from pmedge.schemas import PM_BOOK_EVENTS
from pmedge.timeutil import MIN_NS, et_ns, now_ns

log = logging.getLogger(__name__)

BASE_URL = "https://api.predexon.com/v2/polymarket/orderbooks"
PAGE_LIMIT = 200
MS_NS = 1_000_000


class RateLimiter:
    """Minimum spacing between calls, shared across threads."""

    def __init__(self, min_interval_s: float):
        self.min_interval_s = min_interval_s
        self._next = 0.0
        self._lock = threading.Lock()

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            sleep = self._next - now
            self._next = max(now, self._next) + self.min_interval_s
        if sleep > 0:
            time.sleep(sleep)


def get_json(
    client: httpx.Client,
    url: str,
    params: dict,
    limiter: RateLimiter | None = None,
    headers: dict | None = None,
    max_tries: int = 8,
    sleep: Callable[[float], None] = time.sleep,
) -> dict:
    """GET with rate limiting and exponential backoff on 429, 5xx and transport errors."""
    delay = 2.0
    for attempt in range(1, max_tries + 1):
        if limiter:
            limiter.wait()
        try:
            r = client.get(url, params=params, headers=headers)
        except httpx.TransportError as e:
            if attempt == max_tries:
                raise
            log.warning("transport error %s, retry in %.0fs", type(e).__name__, delay)
            sleep(delay + random.random())
            delay = min(delay * 2, 60)
            continue
        if r.status_code == 429 or r.status_code >= 500:
            if attempt == max_tries:
                r.raise_for_status()
            ra = r.headers.get("retry-after")
            wait = float(ra) if ra and ra.replace(".", "", 1).isdigit() else delay
            log.warning("HTTP %s from %s, retry in %.0fs", r.status_code, url, wait)
            sleep(wait + random.random())
            delay = min(delay * 2, 60)
            continue
        r.raise_for_status()
        return r.json()
    raise RuntimeError("unreachable")


def et_day_bounds_ms(d: date) -> tuple[int, int]:
    """[start, end] of the ET calendar date d in Unix ms (end inclusive: next midnight minus 1 ms)."""
    s = et_ns(d, "00:00") // MS_NS
    e = et_ns(d + timedelta(days=1), "00:00") // MS_NS - 1
    return s, e


def fetch_token_range(
    client: httpx.Client,
    api_key: str,
    token_id: str,
    start_ms: int,
    end_ms: int,
    limiter: RateLimiter | None = None,
) -> list[dict]:
    """All snapshots for token in [start_ms, end_ms], following pagination_key."""
    out: list[dict] = []
    key = None
    seen_keys: set[str] = set()
    while True:
        params = {"token_id": token_id, "start_time": start_ms, "end_time": end_ms, "limit": PAGE_LIMIT}
        if key:
            params["pagination_key"] = key
        j = get_json(client, BASE_URL, params, limiter, headers={"x-api-key": api_key})
        out.extend(j.get("snapshots") or [])
        pg = j.get("pagination") or {}
        key = pg.get("pagination_key")
        if not pg.get("has_more") or not key or key in seen_keys:
            break
        seen_keys.add(key)
    return out


def load_day_snapshots(
    client: httpx.Client,
    api_key: str,
    token_id: str,
    outcome: str,
    d: date,
    raw_dir: Path,
    limiter: RateLimiter | None = None,
) -> list[dict]:
    """Snapshots for one ET calendar date, from cache when available."""
    cache = Path(raw_dir) / d.isoformat() / f"{outcome}.json"
    if cache.exists():
        return json.loads(cache.read_text())
    s, e = et_day_bounds_ms(d)
    snaps = fetch_token_range(client, api_key, token_id, s, e, limiter)
    # Cache only complete days (ended over an hour ago, so the indexer has caught up).
    if (e + 1) * MS_NS + 60 * MIN_NS < now_ns():
        cache.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache.with_suffix(".tmp")
        tmp.write_text(json.dumps(snaps))
        tmp.replace(cache)
    return snaps


def snapshots_to_rows(snaps: list[dict], outcome: str) -> pl.DataFrame:
    """One row per price level; ts_exch = ts_recv = snapshot timestamp in UTC ns."""
    rows: dict[str, list] = {n: [] for n in PM_BOOK_EVENTS.names}
    seen: set[tuple[str, int]] = set()
    for sn in snaps:
        ts = int(sn["timestamp"]) * MS_NS
        asset = str(sn["assetId"])
        if (asset, ts) in seen:  # identical timestamp twice: keep the first
            continue
        seen.add((asset, ts))
        for side, levels in (("bid", sn.get("bids") or []), ("ask", sn.get("asks") or [])):
            for lv in levels:
                rows["ts_exch"].append(ts)
                rows["ts_recv"].append(ts)
                rows["asset_id"].append(asset)
                rows["outcome"].append(outcome)
                rows["event"].append("snapshot")
                rows["side"].append(side)
                rows["price"].append(float(lv["price"]))
                rows["size"].append(float(lv["size"]))
    df = pl.from_arrow(PM_BOOK_EVENTS.empty_table()) if not rows["ts_exch"] else pl.DataFrame(rows)
    return df.cast({"ts_exch": pl.Int64, "ts_recv": pl.Int64, "price": pl.Float64, "size": pl.Float64})


def book_events_for_day(
    client: httpx.Client,
    api_key: str,
    tokens: dict[str, str],
    d: date,
    raw_dir: Path,
    limiter: RateLimiter | None = None,
) -> pl.DataFrame:
    """tokens: {"yes": token_id, "no": token_id}. Rows sorted by ts, outcome, side, price."""
    frames = [
        snapshots_to_rows(load_day_snapshots(client, api_key, tok, oc, d, raw_dir, limiter), oc)
        for oc, tok in tokens.items()
    ]
    df = pl.concat(frames, how="vertical_relaxed")
    side_order = pl.when(pl.col("side") == "bid").then(0).otherwise(1)
    return df.sort(["ts_exch", "outcome", side_order, "price"], descending=[False, False, False, False])


def snapshot_times(df: pl.DataFrame) -> list[int]:
    return sorted(set(df["ts_exch"].to_list())) if len(df) else []

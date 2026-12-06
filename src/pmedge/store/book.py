"""Order book replay: what did the Yes / No book look like at time t?

Works for both sources:
- Predexon history: event="snapshot" rows only (a full book within 60 s of every trade).
- Live recorder: a "snapshot" (Polymarket `book` message) followed by "change" rows (price_change:
  the new total size at that price; size 0 removes the level).

Every lookup uses ts_recv (when we had the data), never later rows: no peeking.
"""

from __future__ import annotations

import bisect
import heapq
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import polars as pl

from pmedge.store.io import read_days
from pmedge.timeutil import NS

Level = tuple[float, float]  # (price, size)


@dataclass(frozen=True)
class Book:
    outcome: str  # yes | no
    ts_book: int  # ts_recv of the last update included (ns)
    bids: tuple[Level, ...]  # best (highest) first
    asks: tuple[Level, ...]  # best (lowest) first
    ts_query: int = 0  # the time asked for (ns); age = ts_query - ts_book
    in_gap: bool = False  # a logged recorder gap covers ts_query

    @property
    def best_bid(self) -> float | None:
        return self.bids[0][0] if self.bids else None

    @property
    def best_ask(self) -> float | None:
        return self.asks[0][0] if self.asks else None

    @property
    def bid_size(self) -> float:
        return self.bids[0][1] if self.bids else 0.0

    @property
    def ask_size(self) -> float:
        return self.asks[0][1] if self.asks else 0.0

    @property
    def spread(self) -> float | None:
        if self.bids and self.asks:
            return round(self.asks[0][0] - self.bids[0][0], 6)
        return None

    @property
    def age_s(self) -> float:
        return (self.ts_query - self.ts_book) / NS

    def is_stale(self, stale_s: float) -> bool:
        return self.in_gap or self.age_s > stale_s


@dataclass
class _Series:
    ts: list[int] = field(default_factory=list)
    bids: list[tuple[Level, ...]] = field(default_factory=list)
    asks: list[tuple[Level, ...]] = field(default_factory=list)


def _sorted_levels(levels: dict[float, float], side: str, depth: int | None = None) -> tuple[Level, ...]:
    if depth is None:
        prices = sorted(levels, reverse=side == "bid")
    else:
        prices = heapq.nlargest(depth, levels) if side == "bid" else heapq.nsmallest(depth, levels)
    return tuple((p, levels[p]) for p in prices)


class BookReplay:
    """Materialised sequence of book states per outcome, queried by time."""

    def __init__(self, events: pl.DataFrame, gaps: pl.DataFrame | None = None, depth: int | None = 20):
        """depth: levels kept per side in each stored state (None = all). Every snapshot is stored; a change
        is stored only when it alters the visible top `depth` levels, so ts_book is when the visible book last
        changed or was last observed in full."""
        self.depth = depth
        self._series: dict[str, _Series] = {"yes": _Series(), "no": _Series()}
        self._gaps: list[tuple[int, int]] = []
        if gaps is not None and len(gaps):
            self._gaps = sorted(zip(gaps["start_ts"].to_list(), gaps["end_ts"].to_list(), strict=True))
        if len(events):
            self._build(events)

    @classmethod
    def from_days(cls, root: Path, days: list[date], gaps_source: str | None = "polymarket") -> BookReplay:
        ev = read_days(root, "pm_book_events", days)
        gaps = read_days(root, "gaps", days)
        if gaps_source and len(gaps):
            gaps = gaps.filter(pl.col("source") == gaps_source)
        return cls(ev, gaps)

    def _build(self, ev: pl.DataFrame) -> None:
        # Stable sort by arrival, snapshots before changes at the same instant (input order kept otherwise).
        ev = ev.with_columns((pl.col("event") == "change").cast(pl.Int8).alias("_o")).sort(
            ["outcome", "ts_recv", "_o"], maintain_order=True
        )
        depth = self.depth
        for outcome in ("yes", "no"):
            sub = ev.filter(pl.col("outcome") == outcome)
            if not len(sub):
                continue
            series = self._series[outcome]
            ts_l = sub["ts_recv"].to_list()
            kind_l = sub["event"].to_list()
            side_l = sub["side"].to_list()
            px_l = sub["price"].to_list()
            sz_l = sub["size"].to_list()
            bids: dict[float, float] = {}
            asks: dict[float, float] = {}
            n = len(ts_l)
            i = 0
            while i < n:
                ts, kind = ts_l[i], kind_l[i]
                if kind == "snapshot":
                    bids, asks = {}, {}
                # rows that arrived together (same ts_recv and event type) form one update
                while i < n and ts_l[i] == ts and kind_l[i] == kind:
                    book = bids if side_l[i] == "bid" else asks
                    if sz_l[i] <= 0:
                        book.pop(px_l[i], None)
                    else:
                        book[px_l[i]] = sz_l[i]
                    i += 1
                b = _sorted_levels(bids, "bid", depth)
                a = _sorted_levels(asks, "ask", depth)
                if series.ts and series.ts[-1] == ts:
                    series.bids[-1], series.asks[-1] = b, a
                elif kind == "change" and series.ts and series.bids[-1] == b and series.asks[-1] == a:
                    continue  # a change that left the visible top `depth` levels as they were
                else:
                    series.ts.append(int(ts))
                    series.bids.append(b)
                    series.asks.append(a)

    def _in_gap(self, ts: int) -> bool:
        i = bisect.bisect_right(self._gaps, (ts, float("inf"))) - 1
        return i >= 0 and self._gaps[i][0] <= ts <= self._gaps[i][1]

    def at(self, ts: int, outcome: str) -> Book | None:
        """Latest book with ts_recv <= ts, or None if nothing seen yet."""
        s = self._series[outcome]
        i = bisect.bisect_right(s.ts, ts) - 1
        if i < 0:
            return None
        return Book(outcome, s.ts[i], s.bids[i], s.asks[i], ts_query=ts, in_gap=self._in_gap(ts))

    def update_times(self, outcome: str) -> list[int]:
        return list(self._series[outcome].ts)

    def iter_updates(self, outcome: str, after: int, until: int) -> Iterator[Book]:
        """Every book state with after < ts_recv <= until, in order (for exits and labels)."""
        s = self._series[outcome]
        i = bisect.bisect_right(s.ts, after)
        while i < len(s.ts) and s.ts[i] <= until:
            yield Book(outcome, s.ts[i], s.bids[i], s.asks[i], ts_query=s.ts[i], in_gap=self._in_gap(s.ts[i]))
            i += 1

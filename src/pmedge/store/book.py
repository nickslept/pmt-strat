"""Order book replay: what did the Yes / No book look like at time t?

Works for both sources:
- Predexon history: event="snapshot" rows only (a full book within 60 s of every trade).
- Live recorder: a "snapshot" (Polymarket `book` message) followed by "change" rows (price_change:
  the new total size at that price; size 0 removes the level).

Every lookup uses ts_recv (when we had the data), never later rows: no peeking.
"""

from __future__ import annotations

import bisect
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


def _sorted_levels(levels: dict[float, float], side: str) -> tuple[Level, ...]:
    items = [(p, s) for p, s in levels.items() if s > 0]
    items.sort(key=lambda x: -x[0] if side == "bid" else x[0])
    return tuple(items)


class BookReplay:
    """Materialised sequence of book states per outcome, queried by time."""

    def __init__(self, events: pl.DataFrame, gaps: pl.DataFrame | None = None):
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
        ev = ev.sort(["outcome", "ts_recv"], maintain_order=True)
        for outcome in ("yes", "no"):
            sub = ev.filter(pl.col("outcome") == outcome)
            if not len(sub):
                continue
            series = self._series[outcome]
            bids: dict[float, float] = {}
            asks: dict[float, float] = {}
            # group rows that arrived together (same ts_recv and event type)
            for (ts, kind), grp in sub.group_by(["ts_recv", "event"], maintain_order=True):
                if kind == "snapshot":
                    bids, asks = {}, {}
                for side, px, sz in zip(grp["side"], grp["price"], grp["size"], strict=True):
                    book = bids if side == "bid" else asks
                    if sz <= 0:
                        book.pop(px, None)
                    else:
                        book[px] = sz
                state = (_sorted_levels(bids, "bid"), _sorted_levels(asks, "ask"))
                if series.ts and series.ts[-1] == ts:
                    series.bids[-1], series.asks[-1] = state
                else:
                    series.ts.append(int(ts))
                    series.bids.append(state[0])
                    series.asks.append(state[1])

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

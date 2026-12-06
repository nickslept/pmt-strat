"""Fills against the replayed book, with our own fills depleting it.

Shares we take at a price level stay removed from that outcome's book until BookReplay shows a newer
update for that outcome (a new ts_book); then the ledger for that outcome resets.

Buys: one level only (the best ask), as a taker. The shares reachable at that level are
floor(shown size * fill_fraction) minus what we already took there from the same book state, so
repeated buys on an unchanged book never exceed fill_fraction of the shown size in total.

Sells: walk the bid book level by level, at each level's own price, with the taker fee per level.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from pmedge.fees import taker_fee
from pmedge.store.book import Book, Level

EPS = 1e-9


class NoBidError(RuntimeError):
    """A sell was required but the book has no (or not enough) bids. The design assumes this never happens."""


@dataclass(frozen=True)
class Fill:
    price: float
    size: float
    fee: float


@dataclass(frozen=True)
class AskQuote:
    price: float
    raw_size: float  # shown size at that price in the replayed book
    available: float  # whole shares we may still take there (fill_fraction applied, depletion removed)


class BookLedger:
    """Tracks what we consumed from each outcome's current book state."""

    def __init__(self) -> None:
        # outcome -> (ts_book, consumed asks {px: sz}, consumed bids {px: sz})
        self._state: dict[str, tuple[int, dict[float, float], dict[float, float]]] = {}

    def _consumed(self, book: Book) -> tuple[dict[float, float], dict[float, float]]:
        st = self._state.get(book.outcome)
        if st is None or st[0] != book.ts_book:
            st = (book.ts_book, {}, {})
            self._state[book.outcome] = st
        return st[1], st[2]

    @staticmethod
    def _left(levels: tuple[Level, ...], used: dict[float, float]) -> tuple[Level, ...]:
        out = []
        for px, sz in levels:
            rem = sz - used.get(px, 0.0)
            if rem > EPS:
                out.append((px, rem))
        return tuple(out)

    def effective(self, book: Book) -> Book:
        asks_used, bids_used = self._consumed(book)
        return Book(
            book.outcome,
            book.ts_book,
            self._left(book.bids, bids_used),
            self._left(book.asks, asks_used),
            ts_query=book.ts_query,
            in_gap=book.in_gap,
        )

    def ask_quote(self, book: Book, fill_fraction: float) -> AskQuote | None:
        asks_used, _ = self._consumed(book)
        eff = self._left(book.asks, asks_used)
        if not eff:
            return None
        px, left = eff[0]
        raw = dict(book.asks)[px]
        available = math.floor(raw * fill_fraction + EPS) - asks_used.get(px, 0.0)
        available = max(0.0, min(float(available), math.floor(left + EPS)))
        return AskQuote(px, raw, available)

    def buy(self, book: Book, price: float, shares: float, rate: float) -> Fill:
        asks_used, _ = self._consumed(book)
        asks_used[price] = asks_used.get(price, 0.0) + shares
        return Fill(price, shares, taker_fee(shares, price, rate))

    def quote_sell(self, book: Book, shares: float, rate: float) -> tuple[float, float, float]:
        """(gross proceeds, fees, shares fillable) for walking the bids, without consuming them."""
        gross = fees = filled = 0.0
        for px, sz in self.effective(book).bids:
            take = min(sz, shares - filled)
            if take <= EPS:
                break
            gross += take * px
            fees += taker_fee(take, px, rate)
            filled += take
        return gross, fees, filled

    def sell(self, book: Book, shares: float, rate: float, allow_partial: bool = False) -> list[Fill]:
        """Walk the bids for `shares`, consuming them. Raises NoBidError if the depth is short
        (unless allow_partial, which then returns what filled)."""
        _, bids_used = self._consumed(book)
        eff = self.effective(book).bids
        if not eff:
            raise NoBidError(
                f"{book.outcome} book at ts_book={book.ts_book} has no bids; cannot sell {shares}"
            )
        fills: list[Fill] = []
        rem = shares
        for px, sz in eff:
            if rem <= EPS:
                break
            take = min(sz, rem)
            bids_used[px] = bids_used.get(px, 0.0) + take
            fills.append(Fill(px, take, taker_fee(take, px, rate)))
            rem -= take
        if rem > EPS and not allow_partial:
            raise NoBidError(
                f"{book.outcome} book at ts_book={book.ts_book} has only {shares - rem} shares of bids; "
                f"cannot sell {shares}"
            )
        return fills

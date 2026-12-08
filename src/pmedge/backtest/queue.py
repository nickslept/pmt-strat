"""Queue-based fill model for resting (maker) limit orders.

Rules (Nick, Dec 6: queue-based):
- A new order joins the BACK of the queue at its price: `ahead` = the shares already resting at that price.
- A trade at our price on our side uses up `ahead` first; whatever is left of the trade fills us (partial fills ok).
- A trade printed THROUGH our price (below our bid, above our ask) means our whole level traded: we fill fully.
- If the opposite side of the book reaches our price (best ask <= our bid, best bid >= our ask), we fill fully.
- Size leaving our level without a trade is a cancel. The data cannot say where in the queue it was. Credit:
  "proportional" (default): ahead shrinks by cancel * ahead / level size, i.e. cancels are spread evenly over the
  queue; "none": cancels never move us up (worst case).
- Data API trade timestamps can trail the book change they caused by a few seconds. When the book shows our
  level shrinking before the trade arrives, that drop already moved us up (it looked like a cancel, or our queue
  shrank to the level size); a trade at our price within `trade_lag_s` after such a drop uses up those credits
  first, so one trade is not counted twice.
- Repricing = cancel + new order at the back of the new queue (the caller does this).
- Our hypothetical orders never change the real book or the real trades (standard backtest assumption).

Trades come from the Polymarket Data API (whole-second timestamps). A trade in either token is mapped into the
other token's terms (Yes at q = No at 1 - q, same shares), since the two books are one order book. Trades are
applied at the start of their second, before that second's book updates, using the book as it stood then.
"""

from __future__ import annotations

import heapq
from collections.abc import Iterator
from dataclasses import dataclass, field

import polars as pl

from pmedge.store.book import Book, BookReplay

EPS = 1e-9
OUTCOMES = ("yes", "no")


def level_size(levels: tuple[tuple[float, float], ...], price: float) -> float | None:
    """Size at `price`, 0.0 if the price is inside the shown depth but empty, None if beyond the shown depth."""
    for p, s in levels:
        if abs(p - price) < 1e-6:
            return s
    if not levels:
        return 0.0
    return None if len(levels) >= 20 and _beyond(levels, price) else 0.0


def _beyond(levels, price) -> bool:
    first, last = levels[0][0], levels[-1][0]
    return (price < last - 1e-6) if first > last else (price > last + 1e-6)


@dataclass
class Order:
    oid: int
    outcome: str
    side: str  # bid (we buy) | ask (we sell)
    price: float
    shares: float  # still open
    ahead: float
    placed_ts: int
    tag: object = None  # caller's payload (e.g. lot id, probe id)
    last_level: float = 0.0  # real level size at our price at the last event
    traded_since: float = 0.0  # trade volume at our price since the last book event
    filled: float = 0.0
    # (ts, shares) by which book drops without a matching trade moved us up; a trade printed shortly after
    # (Data API timestamps can trail the book by a few seconds) uses these first, so one trade is not counted twice
    credits: list = field(default_factory=list)


@dataclass(frozen=True)
class FillEvent:
    ts: int
    order: Order
    shares: float
    price: float
    reason: str  # trade | trade_through | crossed


@dataclass
class Tape:
    """One day's book updates (both outcomes) and trades, merged in time order."""

    replay: BookReplay
    trades: pl.DataFrame  # pm_trades rows
    events: list[tuple] = field(default_factory=list)

    @classmethod
    def build(cls, replay: BookReplay, trades: pl.DataFrame, start_ns: int, end_ns: int) -> Tape:
        ev: list[tuple] = []
        for o in OUTCOMES:
            for b in replay.iter_updates(o, start_ns, end_ns):
                ev.append((b.ts_book, 1, o, b))
        if len(trades):
            t = trades.filter(pl.col("ts_exch").is_between(start_ns, end_ns))
            for ts, outcome, px, sz in t.select("ts_exch", "outcome", "price", "size").iter_rows():
                for o in OUTCOMES:
                    q = px if o == outcome else round(1.0 - px, 6)
                    ev.append((ts, 0, o, (q, sz)))
        ev.sort(key=lambda e: (e[0], e[1]))
        return cls(replay, trades, ev)

    def __iter__(self) -> Iterator[tuple]:
        return iter(self.events)


class QueueSim:
    """Holds resting orders and turns tape events into fills."""

    def __init__(self, replay: BookReplay, cancel_credit: str = "proportional", trade_lag_s: float = 5.0):
        if cancel_credit not in ("proportional", "none"):
            raise ValueError(cancel_credit)
        self.replay = replay
        self.cancel_credit = cancel_credit
        self.lag_ns = int(trade_lag_s * 1e9)
        self.orders: dict[int, Order] = {}
        # index: (outcome, side, price) -> {oid}
        self._by_level: dict[tuple[str, str, float], set[int]] = {}
        self._next = 1
        self.book: dict[str, Book | None] = {o: None for o in OUTCOMES}

    # -- order management -------------------------------------------------------------------------------
    def place(self, ts: int, outcome: str, side: str, price: float, shares: float, tag=None) -> Order | None:
        book = self.book[outcome] or self.replay.at(ts, outcome)
        self.book[outcome] = book
        price = round(price, 4)
        lvl = 0.0
        if book is not None:
            lvl = level_size(book.bids if side == "bid" else book.asks, price) or 0.0
        o = Order(self._next, outcome, side, price, float(shares), lvl, ts, tag, last_level=lvl)
        self._next += 1
        self.orders[o.oid] = o
        self._by_level.setdefault((outcome, side, price), set()).add(o.oid)
        return o

    def cancel(self, oid: int) -> None:
        o = self.orders.pop(oid, None)
        if o is not None:
            s = self._by_level.get((o.outcome, o.side, o.price))
            if s:
                s.discard(oid)
                if not s:
                    del self._by_level[(o.outcome, o.side, o.price)]

    def _levels(self, outcome: str, side: str) -> list[float]:
        return [p for (oc, sd, p) in self._by_level if oc == outcome and sd == side]

    def _fill(self, ts: int, o: Order, shares: float, reason: str, out: list[FillEvent]) -> None:
        shares = min(shares, o.shares)
        if shares <= EPS:
            return
        o.shares -= shares
        o.filled += shares
        out.append(FillEvent(ts, o, shares, o.price, reason))
        if o.shares <= EPS:
            self.cancel(o.oid)

    # -- events -----------------------------------------------------------------------------------------
    def on_event(self, ev: tuple) -> list[FillEvent]:
        ts, kind, outcome, payload = ev
        out: list[FillEvent] = []
        if kind == 0:
            self._on_trade(ts, outcome, payload[0], payload[1], out)
        else:
            self.book[outcome] = payload
            self._on_book(ts, outcome, payload, out)
        return out

    def _on_trade(self, ts: int, outcome: str, q: float, size: float, out: list[FillEvent]) -> None:
        book = self.book[outcome]
        if book is None:
            return
        bb, ba = book.best_bid, book.best_ask
        hit_bids = bb is not None and q <= bb + 1e-6
        lift_asks = ba is not None and q >= ba - 1e-6
        if hit_bids == lift_asks:  # inside the spread or ambiguous: decide by distance
            if bb is None or ba is None:
                return
            hit_bids = abs(q - bb) <= abs(q - ba)
            lift_asks = not hit_bids
        side = "bid" if hit_bids else "ask"
        for p in self._levels(outcome, side):
            through = (q < p - 1e-6) if side == "bid" else (q > p + 1e-6)
            at = abs(q - p) < 1e-6
            if not (through or at):
                continue
            # FIFO among our own orders at the same price: earlier placements are ahead
            for o in sorted(
                (self.orders[i] for i in self._by_level.get((outcome, side, p), ())), key=lambda x: x.oid
            ):
                if through:
                    self._fill(ts, o, o.shares, "trade_through", out)
                    continue
                o.traded_since += size
                left = size
                o.credits = [(c_ts, c) for c_ts, c in o.credits if c_ts >= ts - self.lag_ns]
                while left > EPS and o.credits:
                    c_ts, c = o.credits[0]
                    u = min(c, left)
                    left -= u
                    if c - u > EPS:
                        o.credits[0] = (c_ts, c - u)
                    else:
                        o.credits.pop(0)
                use = min(o.ahead, left)
                o.ahead -= use
                self._fill(ts, o, left - use, "trade", out)

    def _on_book(self, ts: int, outcome: str, book: Book, out: list[FillEvent]) -> None:
        bb, ba = book.best_bid, book.best_ask
        for side in ("bid", "ask"):
            for p in self._levels(outcome, side):
                ids = sorted(self._by_level.get((outcome, side, p), ()))
                crossed = (
                    (ba is not None and ba <= p + 1e-6)
                    if side == "bid"
                    else (bb is not None and bb >= p - 1e-6)
                )
                for i in ids:
                    o = self.orders[i]
                    if crossed:
                        self._fill(ts, o, o.shares, "crossed", out)
                        continue
                    new = level_size(book.bids if side == "bid" else book.asks, p)
                    if new is None:  # beyond shown depth: no information
                        o.traded_since = 0.0
                        continue
                    drop = o.last_level - new - o.traded_since
                    before = o.ahead
                    if drop > EPS and self.cancel_credit == "proportional" and o.last_level > EPS:
                        o.ahead = max(0.0, o.ahead - drop * min(1.0, o.ahead / o.last_level))
                    o.ahead = min(o.ahead, new)  # can't have more ahead than the level holds
                    if drop > EPS and before - o.ahead > EPS:
                        o.credits.append((ts, before - o.ahead))
                    o.last_level = new
                    o.traded_since = 0.0


def merge_events(*streams: list[tuple]) -> list[tuple]:
    return list(heapq.merge(*streams, key=lambda e: (e[0], e[1])))

"""Polymarket market-channel recorder (public, no credentials).

Websocket: wss://ws-subscriptions-clob.polymarket.com/ws/market
  subscribe: {"assets_ids": [yes, no], "type": "market", "custom_feature_enabled": true}
  heartbeat: send text "PING" every 10 s, server answers "PONG"
  events: book (full snapshot; the initial dump arrives as a JSON list of books without event_type),
          price_change ({"price_changes": [{asset_id, price, size, side BUY|SELL, hash, best_bid, best_ask}]}:
          size is the new total at that price, 0 removes the level), last_trade_price, tick_size_change,
          best_bid_ask.
REST cross-check: https://clob.polymarket.com/book?token_id=... every 5 minutes, stored raw as channel
"rest_book".

Every message is written raw (channel "ws_market") with our receive clock. On disconnect the book is untrusted
until a fresh `book` arrives for every token; the gap (last message received -> fresh book) goes to gaps.jsonl.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import Iterator
from dataclasses import dataclass, field

from pmedge.record.writer import Clock, RawWriter

log = logging.getLogger("pmedge.record.polymarket")

WS_URL = "wss://ws-subscriptions-clob.polymarket.com/ws/market"
REST_URL = "https://clob.polymarket.com/book"
SOURCE = "polymarket"
CH_WS = "ws_market"
CH_REST = "rest_book"
CH_REST_ERR = "rest_error"

PING_EVERY_S = 10.0
STALE_AFTER_S = 30.0  # nothing at all (not even PONG) for this long -> reconnect
REST_EVERY_S = 300.0
# Each hour: unsubscribe + subscribe on the open connection. A plain re-subscribe is answered with
# "NO NEW ASSETS"; unsubscribe + subscribe makes the server send fresh `book` snapshots, so every hourly raw
# file has a full book near its start (compaction never needs to look back far).
RESUB_EVERY_S = 3600.0
RESUB_TIMEOUT_S = 20.0  # no fresh book this long after a resubscribe -> reconnect


# ---------------------------------------------------------------------------------------------------
# Parsing (pure; shared with compaction and tests)
# ---------------------------------------------------------------------------------------------------
def ms_to_ns(ts: str | int | float | None) -> int:
    if ts is None or ts == "":
        return 0
    return int(ts) * 1_000_000


def side_of(pm_side: str) -> str:
    """price_change side: BUY = resting bid, SELL = resting ask."""
    return "bid" if str(pm_side).upper() in ("BUY", "BID") else "ask"


def is_book(m: dict) -> bool:
    et = m.get("event_type")
    if et is not None:
        return et == "book"
    return "bids" in m and "asks" in m and "asset_id" in m


def iter_items(payload: str) -> Iterator[dict]:
    """Messages inside one websocket frame (the server may send a list)."""
    if payload in ("PONG", "PING", ""):
        return
    try:
        obj = json.loads(payload)
    except json.JSONDecodeError:
        return
    if isinstance(obj, list):
        for m in obj:
            if isinstance(m, dict):
                yield m
    elif isinstance(obj, dict):
        yield obj


@dataclass(frozen=True)
class BookMsg:
    asset_id: str
    ts_exch: int
    hash: str
    bids: list[tuple[float, float]]
    asks: list[tuple[float, float]]


@dataclass(frozen=True)
class Change:
    asset_id: str
    ts_exch: int
    side: str  # bid | ask
    price: float
    size: float
    hash: str
    best_bid: float | None
    best_ask: float | None


@dataclass(frozen=True)
class TradeMsg:
    asset_id: str
    ts_exch: int
    price: float
    size: float
    taker_side: str  # buy | sell


def _f(x) -> float | None:
    if x is None or x == "":
        return None
    return float(x)


def parse_book(m: dict) -> BookMsg:
    return BookMsg(
        asset_id=str(m["asset_id"]),
        ts_exch=ms_to_ns(m.get("timestamp")),
        hash=str(m.get("hash", "")),
        bids=[(float(lv["price"]), float(lv["size"])) for lv in m.get("bids") or []],
        asks=[(float(lv["price"]), float(lv["size"])) for lv in m.get("asks") or []],
    )


def parse_changes(m: dict) -> list[Change]:
    ts = ms_to_ns(m.get("timestamp"))
    out = []
    if "price_changes" in m:  # current format
        for c in m["price_changes"] or []:
            out.append(
                Change(
                    asset_id=str(c["asset_id"]),
                    ts_exch=ts,
                    side=side_of(c["side"]),
                    price=float(c["price"]),
                    size=float(c["size"]),
                    hash=str(c.get("hash", "")),
                    best_bid=_f(c.get("best_bid")),
                    best_ask=_f(c.get("best_ask")),
                )
            )
    elif "changes" in m:  # older format: one asset per message
        for c in m["changes"] or []:
            out.append(
                Change(
                    asset_id=str(m["asset_id"]),
                    ts_exch=ts,
                    side=side_of(c["side"]),
                    price=float(c["price"]),
                    size=float(c["size"]),
                    hash=str(m.get("hash", "")),
                    best_bid=None,
                    best_ask=None,
                )
            )
    return out


def parse_trade(m: dict) -> TradeMsg:
    return TradeMsg(
        asset_id=str(m["asset_id"]),
        ts_exch=ms_to_ns(m.get("timestamp")),
        price=float(m["price"]),
        size=float(m["size"]),
        taker_side=str(m.get("side", "")).lower(),
    )


# ---------------------------------------------------------------------------------------------------
# In-memory book (status line and live REST check)
# ---------------------------------------------------------------------------------------------------
@dataclass
class LiveBook:
    bids: dict[float, float] = field(default_factory=dict)
    asks: dict[float, float] = field(default_factory=dict)
    trusted: bool = False
    ts_update: int = 0  # ts_recv of the last change applied

    def apply_book(self, b: BookMsg, ts: int) -> None:
        self.bids = {p: s for p, s in b.bids if s > 0}
        self.asks = {p: s for p, s in b.asks if s > 0}
        self.trusted = True
        self.ts_update = ts

    def apply_change(self, c: Change, ts: int) -> None:
        book = self.bids if c.side == "bid" else self.asks
        if c.size <= 0:
            book.pop(c.price, None)
        else:
            book[c.price] = c.size
        self.ts_update = ts

    @property
    def best_bid(self) -> float | None:
        return max(self.bids) if self.bids else None

    @property
    def best_ask(self) -> float | None:
        return min(self.asks) if self.asks else None

    def levels(self) -> tuple[tuple, tuple]:
        return (
            tuple(sorted(self.bids.items(), key=lambda x: -x[0])),
            tuple(sorted(self.asks.items(), key=lambda x: x[0])),
        )


def levels_of(b: BookMsg) -> tuple[tuple, tuple]:
    bids = {p: s for p, s in b.bids if s > 0}
    asks = {p: s for p, s in b.asks if s > 0}
    return (
        tuple(sorted(bids.items(), key=lambda x: -x[0])),
        tuple(sorted(asks.items(), key=lambda x: x[0])),
    )


# ---------------------------------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------------------------------
class PolymarketClient:
    def __init__(
        self,
        yes_token: str,
        no_token: str,
        writer: RawWriter,
        clock: Clock,
        rest_every_s: float = REST_EVERY_S,
        resub_every_s: float = RESUB_EVERY_S,
    ):
        self.tokens = {yes_token: "yes", no_token: "no"}
        self.yes_token, self.no_token = yes_token, no_token
        self.writer, self.clock = writer, clock
        self.rest_every_s, self.resub_every_s = rest_every_s, resub_every_s
        self.books = {"yes": LiveBook(), "no": LiveBook()}
        self.state = "starting"
        self.msg_count = 0  # reset by the status loop
        self.last_rx = 0  # ts of anything received, incl. PONG
        self.book_msgs = 0
        self.change_msgs = 0
        self.trade_msgs = 0
        self.rest_checks = {"ok": 0, "diff": 0, "error": 0}
        self.last_rest_result = ""
        # gap bookkeeping: (start_ts, reason) while the book is untrusted after a disconnect / restart
        prev = writer.last_ts(SOURCE)
        self.open_gap: tuple[int, str] | None = (prev, "recorder_restart") if prev else None
        self._fresh: set[str] = set()
        self._resub_pending: set[str] = set()

    # ---- message handling (no network; unit-tested) ---------------------------------------------
    def subscribe_msg(self) -> str:
        return json.dumps(
            {"assets_ids": [self.yes_token, self.no_token], "type": "market", "custom_feature_enabled": True}
        )

    def resubscribe_msgs(self) -> list[str]:
        ids = [self.yes_token, self.no_token]
        return [
            json.dumps({"assets_ids": ids, "operation": "unsubscribe"}),
            json.dumps({"assets_ids": ids, "operation": "subscribe"}),
        ]

    def on_message(self, payload: str, ts: int) -> None:
        self.last_rx = ts
        if payload == "PONG":
            return
        self.writer.write(SOURCE, CH_WS, payload, ts)
        self.msg_count += 1
        for m in iter_items(payload):
            try:
                self._handle(m, ts)
            except (KeyError, ValueError, TypeError) as e:
                log.warning("polymarket: could not parse a message (%s); kept raw", e)

    def _handle(self, m: dict, ts: int) -> None:
        if is_book(m):
            b = parse_book(m)
            outcome = self.tokens.get(b.asset_id)
            if outcome is None:
                return
            self.books[outcome].apply_book(b, ts)
            self.book_msgs += 1
            self._fresh.add(outcome)
            self._resub_pending.discard(outcome)
            if self.open_gap is not None and self._fresh >= {"yes", "no"}:
                start, reason = self.open_gap
                self.writer.write_gap(SOURCE, start, ts, reason)
                log.info(
                    "polymarket: fresh books received, gap closed (%.1f s, %s)", (ts - start) / 1e9, reason
                )
                self.open_gap = None
            return
        et = m.get("event_type")
        if et == "price_change":
            self.change_msgs += 1
            for c in parse_changes(m):
                outcome = self.tokens.get(c.asset_id)
                if outcome is not None:
                    self.books[outcome].apply_change(c, ts)
        elif et == "last_trade_price":
            self.trade_msgs += 1

    def on_disconnect(self, ts: int, reason: str) -> None:
        """Book is untrusted from the last message we received until fresh books arrive."""
        for b in self.books.values():
            b.trusted = False
        self._fresh = set()
        self._resub_pending = set()
        if self.open_gap is None:
            start = self.last_rx or ts
            self.open_gap = (start, reason)

    def on_rest(self, outcome: str, body: str, ts: int) -> str:
        """Record a REST snapshot and compare it with the live book (informational)."""
        self.writer.write(SOURCE, CH_REST, body, ts)
        try:
            b = parse_book(json.loads(body))
        except (ValueError, KeyError, TypeError) as e:
            self.rest_checks["error"] += 1
            return f"{outcome}: unparseable ({e})"
        live = self.books[outcome]
        if not live.trusted:
            return f"{outcome}: live book untrusted"
        same = live.levels() == levels_of(b)
        self.rest_checks["ok" if same else "diff"] += 1
        return f"{outcome}: {'match' if same else 'differs (in-flight updates are normal)'}"

    # ---- network --------------------------------------------------------------------------------
    async def run(self) -> None:
        """Run forever: connect, subscribe, ping, reconnect with backoff."""
        import websockets

        backoff = 1.0
        while True:
            self.state = "connecting"
            connected_at = 0.0
            try:
                async with websockets.connect(
                    WS_URL, ping_interval=None, open_timeout=20, close_timeout=5, max_size=2**24
                ) as ws:
                    self.state = "connected (waiting for book)"
                    connected_at = asyncio.get_running_loop().time()
                    await ws.send(self.subscribe_msg())
                    log.info("polymarket: connected and subscribed to Yes and No")
                    pinger = asyncio.create_task(self._pinger(ws))
                    try:
                        await self._recv_loop(ws)
                    finally:
                        pinger.cancel()
                        with contextlib.suppress(BaseException):
                            await pinger
            except asyncio.CancelledError:
                raise
            except Exception as e:  # network errors of every kind -> reconnect
                reason = type(e).__name__
                log.warning("polymarket: disconnected (%s: %s)", reason, str(e)[:200])
            else:
                reason = "closed"
                log.warning("polymarket: connection closed by server")
            self.state = "disconnected"
            self.on_disconnect(self.clock.now(), f"disconnect:{reason}")
            if connected_at and asyncio.get_running_loop().time() - connected_at > 60:
                backoff = 1.0
            log.info("polymarket: reconnecting in %.0f s", backoff)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 60.0)

    async def _pinger(self, ws) -> None:
        loop = asyncio.get_running_loop()
        last_resub = loop.time()
        while True:
            await asyncio.sleep(PING_EVERY_S)
            await ws.send("PING")
            now = loop.time()
            if self._resub_pending and now - last_resub > RESUB_TIMEOUT_S:
                log.warning("polymarket: no fresh book after resubscribe; reconnecting")
                self._resub_pending = set()
                await ws.close()
                return
            if self.resub_every_s and now - last_resub >= self.resub_every_s:
                last_resub = now
                self._resub_pending = {"yes", "no"}
                for msg in self.resubscribe_msgs():
                    await ws.send(msg)

    async def _recv_loop(self, ws) -> None:
        while True:
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=STALE_AFTER_S)
            except TimeoutError as e:
                raise TimeoutError(f"no message or PONG for {STALE_AFTER_S:.0f} s") from e
            ts = self.clock.now()
            if isinstance(raw, bytes):
                raw = raw.decode("utf-8", errors="replace")
            self.on_message(raw, ts)
            if self.books["yes"].trusted and self.books["no"].trusted:
                self.state = "connected"

    async def rest_loop(self, first_delay_s: float = 15.0) -> None:
        import httpx

        await asyncio.sleep(first_delay_s)
        async with httpx.AsyncClient(timeout=15) as client:
            while True:
                results = []
                for token, outcome in self.tokens.items():
                    try:
                        r = await client.get(REST_URL, params={"token_id": token})
                        ts = self.clock.now()
                        if r.status_code == 200:
                            results.append(self.on_rest(outcome, r.text, ts))
                        else:
                            self.writer.write(
                                SOURCE,
                                CH_REST_ERR,
                                json.dumps({"status": r.status_code, "body": r.text[:500]}),
                                ts,
                            )
                            self.rest_checks["error"] += 1
                            results.append(f"{outcome}: HTTP {r.status_code}")
                    except Exception as e:
                        self.rest_checks["error"] += 1
                        results.append(f"{outcome}: {type(e).__name__}")
                self.last_rest_result = "; ".join(results)
                log.info("polymarket REST snapshot: %s", self.last_rest_result)
                await asyncio.sleep(self.rest_every_s)

    # ---- status ---------------------------------------------------------------------------------
    def status(self, now: int) -> str:
        y = self.books["yes"]
        bb = f"{y.best_bid:.3f}" if y.best_bid is not None else "-"
        ba = f"{y.best_ask:.3f}" if y.best_ask is not None else "-"
        age = f"{(now - y.ts_update) / 1e9:.0f}s" if y.ts_update else "n/a"
        trust = "trusted" if (y.trusted and self.books["no"].trusted) else "UNTRUSTED"
        return (
            f"polymarket {self.state}, {self.msg_count} msg/min, Yes bid {bb} / ask {ba} ({trust}), "
            f"last book update {age} ago, REST checks ok={self.rest_checks['ok']} diff={self.rest_checks['diff']}"
            f" err={self.rest_checks['error']}"
        )

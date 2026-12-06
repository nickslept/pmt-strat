"""Alpaca IEX real-time stream recorder (quotes and trades for the config symbols).

Speaks the same protocol as alpaca-py's StockDataStream(feed=DataFeed.IEX) (wss://stream.data.alpaca.markets/v2/iex)
but in JSON over `websockets` directly, so that the message can be stored exactly as received and every
disconnect / reconnect is visible to us (alpaca-py reconnects internally and hides gaps).

Protocol: connect -> [{"T":"success","msg":"connected"}]; send auth -> [{"T":"success","msg":"authenticated"}]
or [{"T":"error","code":406,"msg":"connection limit exceeded"}]; send subscribe -> [{"T":"subscription",...}].
Data: quotes {"T":"q","S","bx","bp","bs","ax","ap","as","c","z","t"}, trades {"T":"t","S","i","x","p","s","c","z","t"}.
`t` is RFC 3339 with up to nanosecond precision. Sizes in the v2 stream are shares.

Free plan: one connection and 30 channel subscriptions (quotes + trades count separately; 18 quotes + 13 trades
is refused with 405 "symbol limit exceeded"). So: quotes for every symbol (the midpoint is the price), trades for
the first 30 - n symbols in config order (the 7 named stocks, SOXX, MSFT, GOOGL, AMZN, META with 18 symbols).

Keys come from pmedge.config.secret and are never logged or written (only received frames are stored).
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime

from pmedge.record.writer import Clock, RawWriter
from pmedge.timeutil import NS

log = logging.getLogger("pmedge.record.alpaca")

WS_URL = "wss://stream.data.alpaca.markets/v2/iex"
SUBSCRIPTION_LIMIT = 30
SOURCE = "alpaca"
CHANNEL = "iex"

CONNECTION_LIMIT_MSG = (
    "alpaca: CONNECTION LIMIT EXCEEDED (code 406). The free plan allows one stream connection per account and "
    "another program is already using it (a second recorder, a notebook, a trading app with the same keys). "
    "Close the other connection; retrying in 60 s. Polymarket recording continues meanwhile."
)


def parse_rfc3339_ns(s: str) -> int:
    """'2026-12-07T14:30:00.123456789Z' -> UTC ns (keeps all fractional digits)."""
    s = s.strip()
    tz = "+00:00"
    if s.endswith("Z"):
        s = s[:-1]
    elif len(s) > 6 and s[-6] in "+-" and s[-3] == ":":
        s, tz = s[:-6], s[-6:]
    frac = 0
    if "." in s:
        s, f = s.split(".", 1)
        frac = int((f + "000000000")[:9])
    dt = datetime.fromisoformat(s + tz).astimezone(UTC)
    return int(dt.timestamp()) * NS + frac


def iter_msgs(payload: str):
    try:
        obj = json.loads(payload)
    except json.JSONDecodeError:
        return
    if isinstance(obj, dict):
        obj = [obj]
    if isinstance(obj, list):
        for m in obj:
            if isinstance(m, dict):
                yield m


def parse_quote(m: dict, ts_recv: int) -> dict:
    return {
        "ts_exch": parse_rfc3339_ns(m["t"]),
        "ts_recv": ts_recv,
        "symbol": m["S"],
        "bid_px": float(m.get("bp", 0.0)),
        "bid_sz": float(m.get("bs", 0.0)),
        "ask_px": float(m.get("ap", 0.0)),
        "ask_sz": float(m.get("as", 0.0)),
    }


def parse_trade(m: dict, ts_recv: int) -> dict:
    c = m.get("c") or []
    return {
        "ts_exch": parse_rfc3339_ns(m["t"]),
        "ts_recv": ts_recv,
        "symbol": m["S"],
        "px": float(m["p"]),
        "sz": float(m["s"]),
        "conditions": ",".join(str(x) for x in c) if isinstance(c, list) else str(c),
    }


class AlpacaAuthError(Exception):
    def __init__(self, code: int | None, msg: str):
        super().__init__(f"{msg} ({code})")
        self.code, self.msg = code, msg


class AlpacaClient:
    def __init__(self, symbols: list[str], writer: RawWriter, clock: Clock, key_loader=None):
        self.symbols = list(symbols)
        self.trade_symbols = self.symbols[: max(0, SUBSCRIPTION_LIMIT - len(self.symbols))]
        self.writer, self.clock = writer, clock
        self._key_loader = key_loader
        self.state = "starting"
        self.msg_count = 0
        self.quotes = 0
        self.trades = 0
        self.last_data = 0
        prev = writer.last_ts(SOURCE)
        self.open_gap: tuple[int, str] | None = (prev, "recorder_restart") if prev else None

    def _keys(self) -> tuple[str, str]:
        if self._key_loader is not None:
            return self._key_loader()
        from pmedge.config import secret

        return secret("ALPACA_API_KEY"), secret("ALPACA_SECRET_KEY")

    # ---- message handling (no network; unit-tested) ---------------------------------------------
    def on_message(self, payload: str, ts: int) -> list[dict]:
        self.writer.write(SOURCE, CHANNEL, payload, ts)
        self.msg_count += 1
        msgs = list(iter_msgs(payload))
        for m in msgs:
            t = m.get("T")
            if t == "q":
                self.quotes += 1
                self.last_data = ts
            elif t == "t":
                self.trades += 1
                self.last_data = ts
            elif t == "subscription":
                if self.open_gap is not None:
                    start, reason = self.open_gap
                    self.writer.write_gap(SOURCE, start, ts, reason)
                    self.open_gap = None
                self.state = "subscribed"
            elif t == "error":
                log.error("alpaca: server error %s: %s", m.get("code"), m.get("msg"))
        return msgs

    def on_disconnect(self, ts: int, reason: str) -> None:
        if self.open_gap is None:
            self.open_gap = (ts, reason)

    # ---- network --------------------------------------------------------------------------------
    async def _recv(self, ws, timeout: float = 20.0) -> list[dict]:
        raw = await asyncio.wait_for(ws.recv(), timeout=timeout)
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", errors="replace")
        return self.on_message(raw, self.clock.now())

    async def _session(self) -> None:
        import websockets

        try:
            key, sec = self._keys()
        except RuntimeError as e:
            raise AlpacaAuthError(None, f"keys missing: {e}") from None
        self.state = "connecting"
        async with websockets.connect(WS_URL, ping_interval=20, ping_timeout=30, open_timeout=20) as ws:
            await self._recv(ws)  # connected
            await ws.send(json.dumps({"action": "auth", "key": key, "secret": sec}))
            del key, sec
            for m in await self._recv(ws):
                if m.get("T") == "error":
                    raise AlpacaAuthError(m.get("code"), str(m.get("msg", "")))
            await ws.send(
                json.dumps({"action": "subscribe", "quotes": self.symbols, "trades": self.trade_symbols})
            )
            self.state = "subscribing"
            log.info(
                "alpaca: authenticated, subscribing to IEX quotes for %d symbols and trades for %d",
                len(self.symbols),
                len(self.trade_symbols),
            )
            while True:
                # quiet outside market hours is normal; websockets' own ping/pong detects dead links
                try:
                    msgs = await self._recv(ws, timeout=3600)
                except TimeoutError:
                    continue
                for m in msgs:
                    if m.get("T") == "error" and m.get("code") == 406:
                        raise AlpacaAuthError(406, "connection limit exceeded")
                    if m.get("T") == "error" and m.get("code") == 405 and self.trade_symbols:
                        log.error("alpaca: symbol limit exceeded; dropping trade subscriptions (quotes only)")
                        self.trade_symbols = []
                        await ws.send(json.dumps({"action": "subscribe", "quotes": self.symbols}))

    async def run(self) -> None:
        backoff = 2.0
        while True:
            started = asyncio.get_running_loop().time()
            wait = None
            try:
                await self._session()
                reason = "closed"
            except asyncio.CancelledError:
                raise
            except AlpacaAuthError as e:
                reason = f"auth:{e.code}"
                if e.code == 406:
                    log.error(CONNECTION_LIMIT_MSG)
                    self.state = "connection limit exceeded"
                    wait = 60.0
                else:
                    log.error(
                        "alpaca: authentication failed: %s. Check ALPACA_API_KEY / ALPACA_SECRET_KEY in .env; "
                        "retrying in 300 s",
                        e.msg,
                    )
                    self.state = "auth failed"
                    wait = 300.0
            except Exception as e:
                reason = type(e).__name__
                log.warning("alpaca: disconnected (%s: %s)", reason, str(e)[:200])
            if self.state not in ("connection limit exceeded", "auth failed"):
                self.state = "disconnected"
            self.on_disconnect(self.clock.now(), f"disconnect:{reason}")
            if asyncio.get_running_loop().time() - started > 120:
                backoff = 2.0
            delay = wait if wait is not None else backoff
            log.info("alpaca: reconnecting in %.0f s", delay)
            await asyncio.sleep(delay)
            backoff = min(backoff * 2, 60.0)

    def status(self, now: int) -> str:
        age = f", last data {(now - self.last_data) / 1e9:.0f}s ago" if self.last_data else ""
        return f"alpaca {self.state}, {self.msg_count} msg/min{age}"

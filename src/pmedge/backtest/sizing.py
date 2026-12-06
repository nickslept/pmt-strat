"""Fractional Kelly sizing for one lot, with the best-ask, per-side and minimum-order caps.

W = profit_per_share (the target already clears both fees).
L = entry_px - stop_px + entry fee/share + exit fee/share at the stop price.
f* = p - (1 - p) * L / W  (full-Kelly fraction of equity put at risk).
Kelly shares = floor(kelly_fraction * f* * equity / L).
Shares = min(Kelly shares, best-ask cap, room under max_position_per_side); skipped below min_order_shares.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from pmedge.fees import fee_per_share

EPS = 1e-9


def loss_per_share(entry_px: float, stop_px: float, rate: float) -> float:
    return entry_px - stop_px + fee_per_share(entry_px, rate) + fee_per_share(stop_px, rate)


def kelly_f(p: float, win: float, loss: float) -> float:
    return p - (1.0 - p) * loss / win


@dataclass(frozen=True)
class Size:
    f_star: float
    win: float
    loss: float
    expected_profit: float  # per share: p * W - (1 - p) * L
    kelly_shares: float
    shares: float  # final size, 0 if skipped
    cap_bound: str | None  # kelly | ask_size | position | min_order (None if no edge)
    reason: str | None  # None if tradable, else no_edge | min_order


def size_lot(
    p: float,
    entry_px: float,
    stop_px: float,
    *,
    profit_per_share: float,
    rate: float,
    kelly_fraction: float,
    equity: float,
    ask_cap: float,
    position_room: float,
    min_order: float,
    fixed_shares: float | None = None,
) -> Size:
    win = profit_per_share
    loss = loss_per_share(entry_px, stop_px, rate)
    f = kelly_f(p, win, loss)
    ev = p * win - (1.0 - p) * loss
    if fixed_shares is not None:
        shares = float(min(fixed_shares, ask_cap, max(position_room, 0.0)))
        if shares < min_order:
            return Size(f, win, loss, ev, 0.0, 0.0, "min_order", "min_order")
        return Size(f, win, loss, ev, float(fixed_shares), shares, "fixed", None)
    if f <= 0 or ev <= 0 or equity <= 0:
        return Size(f, win, loss, ev, 0.0, 0.0, None, "no_edge")
    kelly_shares = float(math.floor(kelly_fraction * f * equity / loss + EPS))
    caps = [
        ("kelly", kelly_shares),
        ("ask_size", float(ask_cap)),
        ("position", float(max(position_room, 0.0))),
    ]
    bound, shares = min(caps, key=lambda c: c[1])  # ties keep the first: kelly, ask_size, position
    if shares < min_order:
        return Size(f, win, loss, ev, kelly_shares, 0.0, "min_order", "min_order")
    return Size(f, win, loss, ev, kelly_shares, shares, bound, None)

"""Polymarket Tech-market taker fee: fee = shares * rate * p * (1 - p). Makers and merges pay nothing."""

from __future__ import annotations


def taker_fee(shares: float, price: float, rate: float = 0.04) -> float:
    if not 0.0 <= price <= 1.0:
        raise ValueError(f"price out of range: {price}")
    return shares * rate * price * (1.0 - price)


def fee_per_share(price: float, rate: float = 0.04) -> float:
    return taker_fee(1.0, price, rate)


def target_bid(entry_px: float, profit_per_share: float, rate: float = 0.04, tick: float = 0.01) -> float:
    """Lowest bid (on the tick grid) at which selling clears entry + both fees + profit per share."""
    need = entry_px + fee_per_share(entry_px, rate) + profit_per_share
    px = round(entry_px, 2)
    while px <= 1.0 + 1e-9:
        if px - fee_per_share(min(px, 1.0), rate) >= need - 1e-12:
            return round(px, 2)
        px = round(px + tick, 2)
    return float("inf")

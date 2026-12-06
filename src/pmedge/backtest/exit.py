"""Exits: per-lot take-profit / stop on each book update, and the end-of-day closing exit."""

from __future__ import annotations

from pmedge.backtest.fills import EPS, BookLedger, NoBidError
from pmedge.backtest.lots import Portfolio
from pmedge.store.book import Book, BookReplay


def check_lot_exits(port: Portfolio, ledger: BookLedger, book: Book, rate: float) -> list[dict]:
    """Run on a new book update of book.outcome. Lots are checked oldest first; each sale depletes the
    bids, so the next lot sees what is left. Take-profit if best bid >= target, stop if best bid <= stop;
    either sells the lot walking the bids (gap fills below the stop are real). If the bids run out, the
    unsold part of the lot stays open."""
    rows = []
    for lot in port.lots(book.outcome):
        if lot.fill_ts >= book.ts_book:
            continue
        bb = ledger.effective(book).best_bid
        if bb is None:
            continue
        if bb >= lot.target_px - EPS:
            reason = "take_profit"
        elif bb <= lot.stop_px + EPS:
            reason = "stop"
        else:
            continue
        fills = ledger.sell(book, lot.shares, rate, allow_partial=True)
        row = port.close_sold(lot, fills, book.ts_book, reason)
        if row is not None:
            rows.append(row)
    return rows


def _book(replay: BookReplay, ts: int, outcome: str) -> Book:
    b = replay.at(ts, outcome)
    if b is None or not b.bids:
        raise NoBidError(
            f"no {outcome} bids at the closing exit (ts={ts}); the design assumes a bid always exists"
        )
    return b


def eod_exit(port: Portfolio, ledger: BookLedger, replay: BookReplay, exit_ns: int, rate: float) -> dict:
    """Closing exit at exit_ns. Pairs = min(Yes held, No held), taken from each side's lots oldest first.

    Sell value = walking both bid books for the pair count minus exit fees; merge value = $1.00 per pair.
    Sell both legs only if sell value > merge value (tie -> merge; too little bid depth -> merge).
    Then sell the remainder walking the bids. Returns a summary of the decision.
    """
    yes_held, no_held = port.held("yes"), port.held("no")
    pairs = min(yes_held, no_held)
    info = {"pairs": pairs, "mode": None, "sell_value": None, "merge_value": pairs}
    if pairs > EPS:
        by, bn = _book(replay, exit_ns, "yes"), _book(replay, exit_ns, "no")
        gy, fy, qy = ledger.quote_sell(by, pairs, rate)
        gn, fn, qn = ledger.quote_sell(bn, pairs, rate)
        feasible = qy >= pairs - EPS and qn >= pairs - EPS
        sell_value = gy + gn - fy - fn
        info["sell_value"] = sell_value if feasible else None
        mode = "sell" if feasible and sell_value > pairs * 1.0 + EPS else "merge"
        info["mode"] = mode
        for outcome, book in (("yes", by), ("no", bn)):
            left = pairs
            for lot in port.lots(outcome):
                if left <= EPS:
                    break
                n = min(lot.shares, left)
                if mode == "merge":
                    port.close_merged(lot, n, exit_ns)
                else:
                    port.close_sold(lot, ledger.sell(book, n, rate), exit_ns, "eod_sell")
                left -= n
    # remainder: whatever is still open sells at the bids, oldest lot first
    for outcome in ("yes", "no"):
        lots = port.lots(outcome)
        if not lots:
            continue
        book = _book(replay, exit_ns, outcome)
        for lot in lots:
            port.close_sold(lot, ledger.sell(book, lot.shares, rate), exit_ns, "eod_sell")
    if port.open_lots:
        raise RuntimeError(f"positions left open after the closing exit: {port.open_lots}")
    return info

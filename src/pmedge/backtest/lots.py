"""Per-lot bookkeeping. Each buy is a lot; each (partial) close writes one trade_log row.

A lot closed in several pieces (partial take-profit, part merged and part sold at the close) gives
several rows with the same lot_id; each row carries its share count, its pro-rata entry fee and its P&L.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from pmedge.backtest.fills import Fill

EPS = 1e-9


@dataclass
class Lot:
    lot_id: int
    outcome: str
    entry_ts: int  # decision time t (grid); the fill used the book at t + latency
    fill_ts: int  # t + latency; exits are checked on book updates strictly after this
    entry_px: float
    shares: float  # shares still open
    entry_fee_ps: float  # entry fee per share
    target_px: float
    stop_px: float
    entry_book_age_s: float
    p_cal: float
    initial_shares: float = 0.0

    def __post_init__(self) -> None:
        if not self.initial_shares:
            self.initial_shares = self.shares


@dataclass
class Portfolio:
    bankroll: float
    realised: float = 0.0
    open_lots: list[Lot] = field(default_factory=list)
    rows: list[dict] = field(default_factory=list)
    next_id: int = 1

    @property
    def equity(self) -> float:
        return self.bankroll + self.realised

    def held(self, outcome: str) -> float:
        return sum(lot.shares for lot in self.open_lots if lot.outcome == outcome)

    def lots(self, outcome: str) -> list[Lot]:
        """Open lots of one outcome, oldest first."""
        return [lot for lot in self.open_lots if lot.outcome == outcome]

    def open(self, **kw) -> Lot:
        lot = Lot(lot_id=self.next_id, **kw)
        self.next_id += 1
        self.open_lots.append(lot)
        return lot

    def _close(
        self, lot: Lot, shares: float, exit_ts: int, gross: float, exit_fee: float, reason: str
    ) -> dict:
        if shares > lot.shares + EPS:
            raise ValueError(f"lot {lot.lot_id}: closing {shares} > open {lot.shares}")
        entry_fee = lot.entry_fee_ps * shares
        pnl = gross - shares * lot.entry_px - entry_fee - exit_fee
        row = {
            "lot_id": lot.lot_id,
            "outcome": lot.outcome,
            "entry_ts": lot.entry_ts,
            "entry_px": lot.entry_px,
            "shares": shares,
            "entry_fee": entry_fee,
            "exit_ts": exit_ts,
            "exit_px": gross / shares,
            "exit_fee": exit_fee,
            "exit_reason": reason,
            "pnl": pnl,
            "entry_book_age_s": lot.entry_book_age_s,
            "p_cal": lot.p_cal,
        }
        self.rows.append(row)
        self.realised += pnl
        lot.shares -= shares
        if lot.shares <= EPS:
            lot.shares = 0.0
            self.open_lots.remove(lot)
        return row

    def close_sold(self, lot: Lot, fills: list[Fill], exit_ts: int, reason: str) -> dict | None:
        shares = sum(f.size for f in fills)
        if shares <= EPS:
            return None
        gross = sum(f.size * f.price for f in fills)
        return self._close(lot, shares, exit_ts, gross, sum(f.fee for f in fills), reason)

    def close_merged(self, lot: Lot, shares: float, exit_ts: int) -> dict:
        """Merge leg: each share of the lot is credited $0.50 (half of the $1.00 pair), no fee.

        Per pair, Yes leg P&L = 0.5 - yes px - yes fee/share and No leg P&L = 0.5 - no px - no fee/share,
        which sum exactly to the design's $1.00 - both entry prices - both entry fees.
        """
        return self._close(lot, shares, exit_ts, 0.5 * shares, 0.0, "eod_merge")

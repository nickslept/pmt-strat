from __future__ import annotations

from datetime import date

import polars as pl
import pytest

from pmedge.report.metrics import compute, max_drawdown


def _log():
    return pl.DataFrame(
        {
            "lot_id": [1, 2, 3, 3],
            "outcome": ["yes", "no", "yes", "yes"],
            "shares": [100.0, 50.0, 60.0, 40.0],
            "entry_fee": [1.0, 0.5, 0.6, 0.4],
            "exit_fee": [1.0, 0.5, 0.0, 0.4],
            "exit_reason": ["take_profit", "stop", "eod_merge", "eod_sell"],
            "pnl": [3.0, -4.0, 2.0, -0.5],
        }
    )


def test_hand_computed():
    eq = pl.DataFrame(
        {
            "date": [date(2026, 11, 2), date(2026, 11, 3), date(2026, 11, 4)],
            "pnl": [3.0, -4.0, 1.5],
            "equity": [1003.0, 999.0, 1000.5],
            "exposure": [0.1, 0.2, 0.0],
            "n_trades": [1, 1, 1],
        }
    )
    m = compute(_log(), eq, 1000.0)
    assert m["lots"] == 3
    assert m["net_pnl"] == pytest.approx(0.5)
    assert m["pnl_per_share"] == pytest.approx(0.5 / 250)
    assert m["max_drawdown"] == pytest.approx(4.0)
    assert m["max_drawdown_pct"] == pytest.approx(4.0 / 1003.0)
    assert m["hit_rate"] == pytest.approx(1 / 3)
    assert m["exit_mix"]["eod_merge"] == pytest.approx(1 / 3)  # lot 3: merge covers most shares
    assert m["profit_factor"] == pytest.approx((3.0 + 1.5) / 4.0)
    assert m["expectancy"] == pytest.approx(0.5 / 3)
    assert m["avg_win"] == pytest.approx(2.25) and m["avg_loss"] == pytest.approx(-4.0)
    assert m["fees"] == pytest.approx(4.4)


def test_drawdown_from_start():
    assert max_drawdown([990.0, 995.0], 1000.0) == (10.0, 0.01)

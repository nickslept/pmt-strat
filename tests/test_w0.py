from __future__ import annotations

from datetime import date

import pytest
import yaml
from pydantic import ValidationError

from pmedge.config import DEFAULT_CONFIG, Settings, load_settings
from pmedge.fees import fee_per_share, taker_fee, target_bid
from pmedge.schemas import TABLES
from pmedge.store.io import read_days
from pmedge.timeutil import ET, et_ns, from_ns, session_times, trading_days


def test_config_loads():
    s = load_settings()
    assert s.trading.fee_rate == 0.04
    assert len(s.symbols) == 18
    assert s.market.condition_id.startswith("0x4e6916")


def test_config_rejects_unknown_key(tmp_path):
    raw = yaml.safe_load(DEFAULT_CONFIG.read_text())
    raw["trading"]["bogus"] = 1
    with pytest.raises(ValidationError):
        Settings.model_validate(raw)
    raw = yaml.safe_load(DEFAULT_CONFIG.read_text())
    raw["nope"] = 1
    with pytest.raises(ValidationError):
        Settings.model_validate(raw)


def test_overrides():
    s = load_settings().with_overrides(**{"trading.fill_fraction": 0.5})
    assert s.trading.fill_fraction == 0.5
    with pytest.raises(KeyError):
        load_settings().with_overrides(**{"trading.nope": 1})


def test_fee_at_48c():
    assert taker_fee(1, 0.48) == pytest.approx(0.009984, abs=1e-6)
    assert fee_per_share(0.0) == 0 and fee_per_share(1.0) == 0


def test_target_bid_clears_costs():
    t = target_bid(0.48, 0.03)
    assert t - fee_per_share(t) >= 0.48 + fee_per_share(0.48) + 0.03
    assert (t - 0.01) - fee_per_share(t - 0.01) < 0.48 + fee_per_share(0.48) + 0.03


def test_calendar():
    days = trading_days("2026-11-23", "2026-11-30")
    assert date(2026, 11, 26) not in days  # Thanksgiving
    assert date(2026, 11, 27) in days
    s = session_times(date(2026, 11, 27))
    assert s.early_close
    assert from_ns(s.exit_ns, ET).strftime("%H:%M") == "12:50"
    n = session_times(date(2026, 12, 7))
    assert from_ns(n.open_ns, ET).strftime("%H:%M") == "09:30"
    assert n.close_ns - n.open_ns == int(6.5 * 3600e9)


def test_dst_uses_zoneinfo():
    # Nov 2 2026 is after DST ended (Nov 1): 09:30 ET = 14:30 UTC.
    assert from_ns(et_ns(date(2026, 11, 2), "09:30")).hour == 14
    assert from_ns(et_ns(date(2026, 10, 30), "09:30")).hour == 13


def test_fixtures_match_schemas(cfg, fixture_root, fixture_day):
    for table in ("pm_book_events", "pm_trades", "alpaca_mid_1m"):
        df = read_days(fixture_root, table, [fixture_day])
        assert len(df) > 0
        assert df.columns == TABLES[table].names

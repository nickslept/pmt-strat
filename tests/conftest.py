from __future__ import annotations

import socket
from datetime import date
from pathlib import Path

import pytest

from pmedge.config import load_settings

FIXTURE_ROOT = Path(__file__).parent / "fixtures" / "data"
FIXTURE_DAY = date(2026, 11, 18)


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def guard(*a, **k):
        raise RuntimeError("network access is not allowed in tests")

    monkeypatch.setattr(socket, "create_connection", guard)
    monkeypatch.setattr(socket.socket, "connect", guard)


@pytest.fixture
def cfg():
    s = load_settings()
    # tests were written against the original 3-cent target
    return s.with_overrides(**{"data.root": str(FIXTURE_ROOT), "trading.profit_per_share": 0.03})


@pytest.fixture
def fixture_root() -> Path:
    return FIXTURE_ROOT


@pytest.fixture
def fixture_day() -> date:
    return FIXTURE_DAY

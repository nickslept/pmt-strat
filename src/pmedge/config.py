"""Settings loaded from YAML (config/default.yaml). Unknown keys are rejected."""

from __future__ import annotations

import json
import os
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = REPO_ROOT / "config" / "default.yaml"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class MarketCfg(_Strict):
    name: str
    condition_id: str
    yes_token: str
    no_token: str
    opened: str
    pmdata_slug: str = "ai-bubble-burst-by-june-30-2027"
    tick_size: float = 0.01


class DataCfg(_Strict):
    root: str = "data"
    history_start: str
    history_end: str

    @property
    def root_path(self) -> Path:
        p = Path(self.root)
        return p if p.is_absolute() else REPO_ROOT / p


class GridCfg(_Strict):
    snapshot_interval_s: int = 60
    stale_book_s: int = 30
    old_book_report_s: int = 900


class SessionCfg(_Strict):
    session_start: str = "09:30"
    last_entry: str = "15:30"
    exit_time: str = "15:50"


class TradingCfg(_Strict):
    profit_per_share: float = 0.03
    stop_distance: float = 0.06
    entry_threshold: float = 0.60
    kelly_fraction: float = 0.25
    max_position_per_side: int = 400
    fill_fraction: float = 1.0
    latency_ms: int = 500
    fee_rate: float = 0.04
    min_order_shares: int = 5
    bankroll: float = 1000.0
    # None = fractional Kelly sizing (default). A number = buy this many shares whenever p >= entry_threshold,
    # ignoring Kelly's edge test (threshold sweeps only; still capped by ask size and max position).
    fixed_shares: int | None = None

    @field_validator("fill_fraction", "kelly_fraction")
    @classmethod
    def _unit(cls, v: float) -> float:
        if not 0 < v <= 1:
            raise ValueError("must be in (0, 1]")
        return v


class XgbCfg(_Strict):
    max_depth: int = 3
    n_estimators: int = 200
    learning_rate: float = 0.05
    subsample: float = 0.8
    colsample_bytree: float = 0.8
    min_child_weight: float = 5


class ModelCfg(_Strict):
    train_window_days: int = 20
    window_mode: str = "rolling"
    window_sweep: list[int] = Field(default_factory=lambda: [10, 20, 30])
    calib_days: int = 2
    test_days: int = 1
    xgb: XgbCfg = XgbCfg()

    @field_validator("window_mode")
    @classmethod
    def _mode(cls, v: str) -> str:
        if v not in ("rolling", "expanding"):
            raise ValueError("window_mode must be rolling or expanding")
        return v


class Settings(_Strict):
    market: MarketCfg
    data: DataCfg
    symbols: list[str]
    named_stocks: list[str]
    thresholds: dict[str, float]
    grid: GridCfg = GridCfg()
    session: SessionCfg = SessionCfg()
    trading: TradingCfg = TradingCfg()
    model: ModelCfg = ModelCfg()

    def with_overrides(self, **dotted: object) -> Settings:
        """Return a copy with dotted-key overrides, e.g. {"trading.fill_fraction": 0.5}."""
        d = self.model_dump()
        for key, val in dotted.items():
            node = d
            parts = key.split(".")
            for p in parts[:-1]:
                node = node[p]
            if parts[-1] not in node:
                raise KeyError(key)
            node[parts[-1]] = val
        return Settings.model_validate(d)

    def dump_json(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.model_dump(), indent=2))


def load_settings(path: str | Path | None = None) -> Settings:
    path = Path(path) if path else Path(os.environ.get("PMEDGE_CONFIG", DEFAULT_CONFIG))
    with open(path, encoding="utf-8") as f:
        raw = yaml.safe_load(f)
    return Settings.model_validate(raw)


def load_env() -> None:
    """Load secrets from the repo .env into the environment (never prints them)."""
    from dotenv import load_dotenv

    load_dotenv(REPO_ROOT / ".env", override=False)


def secret(name: str) -> str:
    load_env()
    val = os.environ.get(name)
    if not val:
        raise RuntimeError(f"missing environment variable {name} (set it in .env)")
    return val

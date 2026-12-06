"""Parquet layout: data/parquet/<table>/<YYYY-MM-DD>.parquet (ET trading date). Shared by all workstreams."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import polars as pl
import pyarrow as pa
import pyarrow.parquet as pq

from pmedge.schemas import TABLES, conform


def table_dir(root: Path, table: str) -> Path:
    return Path(root) / "parquet" / table


def table_path(root: Path, table: str, d: date) -> Path:
    return table_dir(root, table) / f"{d.isoformat()}.parquet"


def write_day(root: Path, table: str, d: date, data: pa.Table | pl.DataFrame) -> Path:
    if isinstance(data, pl.DataFrame):
        data = data.to_arrow()
    if table in TABLES:
        data = conform(data, TABLES[table])
    path = table_path(root, table, d)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    pq.write_table(data, tmp, compression="zstd")
    tmp.replace(path)
    return path


def read_days(root: Path, table: str, days: list[date]) -> pl.DataFrame:
    frames = [pl.read_parquet(p) for d in days if (p := table_path(root, table, d)).exists()]
    if not frames:
        schema = TABLES.get(table)
        return pl.from_arrow(schema.empty_table()) if schema is not None else pl.DataFrame()
    return pl.concat(frames, how="vertical_relaxed")


def available_days(root: Path, table: str) -> list[date]:
    d = table_dir(root, table)
    return sorted(date.fromisoformat(p.stem) for p in d.glob("*.parquet")) if d.exists() else []


def reference_path(root: Path, name: str) -> Path:
    """Single-file reference tables, e.g. reference_path(root, "daily_bars") -> data/reference/daily_bars.parquet.

    daily_bars uses the ALPACA_DAILY schema (split-adjusted daily bars back to 2015, all symbols).
    """
    return Path(root) / "reference" / f"{name}.parquet"

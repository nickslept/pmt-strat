"""UTC-nanosecond helpers, Eastern-time edges and the NYSE trading calendar (2026-2027)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
NS = 1_000_000_000
MIN_NS = 60 * NS

# NYSE full holidays and early (13:00 ET) closes.
HOLIDAYS = {
    date(2026, 1, 1),
    date(2026, 1, 19),
    date(2026, 2, 16),
    date(2026, 4, 3),
    date(2026, 5, 25),
    date(2026, 6, 19),
    date(2026, 7, 3),
    date(2026, 9, 7),
    date(2026, 11, 26),
    date(2026, 12, 25),
    date(2027, 1, 1),
    date(2027, 1, 18),
    date(2027, 2, 15),
    date(2027, 3, 26),
    date(2027, 5, 31),
    date(2027, 6, 18),
    date(2027, 7, 5),
    date(2027, 9, 6),
    date(2027, 11, 25),
    date(2027, 12, 24),
}
EARLY_CLOSES = {date(2026, 11, 27), date(2026, 12, 24), date(2027, 11, 26)}


def to_ns(dt: datetime) -> int:
    if dt.tzinfo is None:
        raise ValueError("naive datetime; attach a timezone")
    return int(dt.timestamp()) * NS + dt.microsecond * 1000


def from_ns(ns: int, tz=UTC) -> datetime:
    return datetime.fromtimestamp(ns // NS, tz=tz).replace(microsecond=(ns % NS) // 1000)


def now_ns() -> int:
    import time as _t

    return _t.time_ns()


def parse_date(d: str | date) -> date:
    return d if isinstance(d, date) else date.fromisoformat(d)


def parse_hm(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


def et_ns(d: date, t: time | str) -> int:
    """Eastern wall-clock time on date d, as UTC ns."""
    if isinstance(t, str):
        t = parse_hm(t)
    return to_ns(datetime.combine(d, t, tzinfo=ET))


def et_date(ns: int) -> date:
    return from_ns(ns, ET).date()


def is_trading_day(d: date) -> bool:
    return d.weekday() < 5 and d not in HOLIDAYS


def trading_days(start: str | date, end: str | date) -> list[date]:
    """Trading days in [start, end], inclusive."""
    s, e = parse_date(start), parse_date(end)
    out, d = [], s
    while d <= e:
        if is_trading_day(d):
            out.append(d)
        d += timedelta(days=1)
    return out


def prev_trading_day(d: date) -> date:
    d -= timedelta(days=1)
    while not is_trading_day(d):
        d -= timedelta(days=1)
    return d


@dataclass(frozen=True)
class Session:
    day: date
    open_ns: int
    last_entry_ns: int
    exit_ns: int
    close_ns: int
    early_close: bool


def session_times(d: date, session_start="09:30", last_entry="15:30", exit_time="15:50") -> Session:
    """Session boundaries in UTC ns. On early-close days, last_entry/exit keep their distance to the close."""
    if not is_trading_day(d):
        raise ValueError(f"{d} is not a trading day")
    early = d in EARLY_CLOSES
    close = et_ns(d, "13:00" if early else "16:00")
    normal_close = et_ns(d, "16:00")
    le, ex = et_ns(d, last_entry), et_ns(d, exit_time)
    if early:
        le -= normal_close - close
        ex -= normal_close - close
    return Session(d, et_ns(d, session_start), le, ex, close, early)


def session_from_cfg(d: date, cfg) -> Session:
    s = cfg.session
    return session_times(d, s.session_start, s.last_entry, s.exit_time)


def minute_grid(start_ns: int, end_ns: int, step_s: int = 60) -> list[int]:
    """Grid points start, start+step, ... <= end (inclusive)."""
    step = step_s * NS
    return list(range(start_ns, end_ns + 1, step))

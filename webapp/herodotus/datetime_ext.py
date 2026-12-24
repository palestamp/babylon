from __future__ import annotations

import datetime as _dt
import math
import re
from dataclasses import dataclass

_MIN_PER_DAY = 1440


_ISO_RE = re.compile(
    r"""
    ^
    (?P<year>[+-]?\d{1,})
        (?:-(?P<month>\d{2})
            (?:-(?P<day>\d{2}))?
        )?
    (?:[T ](?P<hour>\d{2}):(?P<minute>\d{2}))?
    (?::
        (?P<second>\d{2})
        (?:\.(?P<fsec>\d{1,9}))?
    )?
    $
    """,
    re.VERBOSE,
)


def _format_year(y: int) -> str:
    if 0 <= y <= 9999:
        return f"{y:04d}"
    sign = "+" if y >= 0 else "-"
    mag = abs(y)
    body = f"{mag:d}" if mag >= 10_000 else f"{mag:04d}"
    return f"{sign}{body}"


def _is_leap(y: int) -> bool:
    return (y % 4 == 0) and ((y % 100 != 0) or (y % 400 == 0))


def _dim(y: int, m: int) -> int:
    if m == 2:
        return 29 if _is_leap(y) else 28
    return 30 if m in (4, 6, 9, 11) else 31


def _jdn_from_ymd(y: int, m: int, d: int) -> int:
    a = (14 - m) // 12
    y2 = y + 4800 - a
    m2 = m + 12 * a - 3
    return d + (153 * m2 + 2) // 5 + 365 * y2 + y2 // 4 - y2 // 100 + y2 // 400 - 32045


def _ymd_from_jdn(jdn: int) -> tuple[int, int, int]:
    a = jdn + 32044
    b = (4 * a + 3) // 146097
    c = a - (146097 * b) // 4
    d = (4 * c + 3) // 1461
    e = c - (1461 * d) // 4
    m = (5 * e + 2) // 153
    day = e - (153 * m + 2) // 5 + 1
    month = m + 3 - 12 * (m // 10)
    year = 100 * b + d - 4800 + (m // 10)
    return year, month, day


@dataclass(frozen=True)
class HistoricalDateTime:
    """
    Proleptic Gregorian, astronomical year numbering, **minute precision**.
    Single sortable/range key: K = jdn*1440 + minute_of_day  (signed 64-bit friendly).
    """

    y: int
    m: int
    d: int
    hh: int = 0
    mm: int = 0

    # --- normalize & validate ---
    def __post_init__(self) -> None:
        if not (1 <= self.m <= 12):
            raise ValueError("month 1..12")
        if not (1 <= self.d <= _dim(self.y, self.m)):
            raise ValueError("invalid day for month/year")
        total_min = self.hh * 60 + self.mm
        day_delta, tod_min = divmod(total_min, _MIN_PER_DAY)  # handles negatives
        y, m, d = self.y, self.m, self.d
        if day_delta:
            y, m, d = _ymd_from_jdn(_jdn_from_ymd(y, m, d) + day_delta)
        hh, mm = divmod(tod_min, 60)
        object.__setattr__(self, "y", y)
        object.__setattr__(self, "m", m)
        object.__setattr__(self, "d", d)
        object.__setattr__(self, "hh", int(hh))
        object.__setattr__(self, "mm", int(mm))

    # --- deriveds ---
    @property
    def jdn(self) -> int:
        return _jdn_from_ymd(self.y, self.m, self.d)

    @property
    def minute_of_day(self) -> int:
        return self.hh * 60 + self.mm  # 0..1439

    @property
    def key(self) -> int:
        return self.jdn * _MIN_PER_DAY + self.minute_of_day  # collapsed INTEGER

    def __int__(self) -> int:
        return self.key

    # --- I/O ---
    def to_iso(self) -> str:
        y = _format_year(self.y)
        base = f"{y}-{self.m:02d}-{self.d:02d}"
        return f"{base}T00:00" if (self.hh == 0 and self.mm == 0) else f"{base}T{self.hh:02d}:{self.mm:02d}"

    def __str__(self) -> str:
        return self.to_iso()

    def __repr__(self) -> str:
        return f"HistoricalDateTime({self.to_iso()!r})"

    @staticmethod
    def from_iso(s: str) -> HistoricalDateTime:
        m = _ISO_RE.match(s)
        if not m:
            raise ValueError("ISO-8601 expected: YYYY-MM-DD")
        y = int(m.group("year"))
        mo = int(m.group("month")) if m.group("month") else 1
        d = int(m.group("day")) if m.group("day") else 1
        hh = int(m.group("hour")) if m.group("hour") else 0
        mm = int(m.group("minute")) if m.group("minute") else 0
        return HistoricalDateTime(y, mo, d, hh, mm)

    # --- key round-trip ---
    @staticmethod
    def from_key(k: int) -> HistoricalDateTime:
        jdn, mod = divmod(int(k), _MIN_PER_DAY)  # mod in 0..1439 even for negatives
        y, m, d = _ymd_from_jdn(jdn)
        hh, mm = divmod(mod, 60)
        return HistoricalDateTime(y, m, d, int(hh), int(mm))

    # --- datetime interop (only if 1..9999) ---
    def to_datetime(self) -> _dt.datetime | None:
        return _dt.datetime(self.y, self.m, self.d, self.hh, self.mm) if 1 <= self.y <= 9999 else None

    @staticmethod
    def from_datetime(dt: _dt.datetime) -> HistoricalDateTime:
        return HistoricalDateTime(dt.year, dt.month, dt.day, dt.hour, dt.minute)

    # --- ordering & hashing ---
    def _key(self) -> tuple[int, int]:
        return (self.jdn, self.minute_of_day)

    def __eq__(self, o: object) -> bool:
        return isinstance(o, HistoricalDateTime) and self._key() == o._key()

    def __lt__(self, o: object) -> bool:
        return self._key() < o._key() if isinstance(o, HistoricalDateTime) else NotImplemented

    def __le__(self, o: object) -> bool:
        return self._key() <= o._key() if isinstance(o, HistoricalDateTime) else NotImplemented

    def __gt__(self, o: object) -> bool:
        return self._key() > o._key() if isinstance(o, HistoricalDateTime) else NotImplemented

    def __ge__(self, o: object) -> bool:
        return self._key() >= o._key() if isinstance(o, HistoricalDateTime) else NotImplemented

    def __hash__(self) -> int:
        return hash(self._key())

    # --- arithmetic (minute precision) ---
    def add_days(self, days: int) -> HistoricalDateTime:
        return HistoricalDateTime.from_key(self.key + days * _MIN_PER_DAY)

    def add_minutes(self, minutes: int) -> HistoricalDateTime:
        return HistoricalDateTime.from_key(self.key + int(minutes))

    def replace(self, **kw: int) -> HistoricalDateTime:
        return HistoricalDateTime(
            kw.get("y", self.y), kw.get("m", self.m), kw.get("d", self.d), kw.get("hh", self.hh), kw.get("mm", self.mm)
        )

    def __add__(self, td: _dt.timedelta) -> HistoricalDateTime:
        if not isinstance(td, _dt.timedelta):
            return NotImplemented
        mins = math.trunc(td.total_seconds() / 60.0)  # drop sub-minute part
        return self.add_minutes(mins)

    def __sub__(self, other: object) -> _dt.timedelta | HistoricalDateTime:
        if isinstance(other, HistoricalDateTime):
            return _dt.timedelta(minutes=(self.key - other.key))
        if isinstance(other, _dt.timedelta):
            return self + (-other)
        return NotImplemented

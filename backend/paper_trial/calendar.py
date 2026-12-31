"""NYSE session calendar (own implementation; oracle-tested, never imports backend).

Holidays: New Year's Day, MLK Day, Presidents Day, Good Friday, Memorial Day, Juneteenth,
Independence Day, Labor Day, Thanksgiving, Christmas. A fixed-date holiday on Saturday moves
to Friday and on Sunday to Monday, computed within the same year (so a Saturday Jan 1 yields
(12, 31) of that year, which is a harmless entry: the preceding year's Dec 31 stays a session,
matching NYSE practice). Early closes are ignored (daily bars only).
"""
from __future__ import annotations

import calendar as _cal
from datetime import date, timedelta

_MONDAY, _THURSDAY = 0, 3


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> tuple[int, int]:
    first = date(year, month, 1)
    d = first + timedelta(days=(weekday - first.weekday()) % 7 + (n - 1) * 7)
    return d.month, d.day


def _last_weekday(year: int, month: int, weekday: int) -> tuple[int, int]:
    d = date(year, month, _cal.monthrange(year, month)[1])
    d -= timedelta(days=(d.weekday() - weekday) % 7)
    return d.month, d.day


def _observed(year: int, month: int, day: int) -> tuple[int, int]:
    d = date(year, month, day)
    if d.weekday() == 5:
        d -= timedelta(days=1)
    elif d.weekday() == 6:
        d += timedelta(days=1)
    return d.month, d.day


def _easter(y: int) -> date:
    a = y % 19
    b, c = divmod(y, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    return date(y, (h + l - 7 * m + 114) // 31, (h + l - 7 * m + 114) % 31 + 1)


def holidays(year: int) -> set[tuple[int, int]]:
    good_friday = _easter(year) - timedelta(days=2)
    return {
        _observed(year, 1, 1),
        _nth_weekday(year, 1, _MONDAY, 3),
        _nth_weekday(year, 2, _MONDAY, 3),
        (good_friday.month, good_friday.day),
        _last_weekday(year, 5, _MONDAY),
        _observed(year, 6, 19),
        _observed(year, 7, 4),
        _nth_weekday(year, 9, _MONDAY, 1),
        _nth_weekday(year, 11, _THURSDAY, 4),
        _observed(year, 12, 25),
    }


def is_session(d: date) -> bool:
    return d.weekday() < 5 and (d.month, d.day) not in holidays(d.year)


def sessions_between(a: date, b: date) -> list[date]:
    """Sessions in [a, b], both ends inclusive; empty if b < a."""
    out, d = [], a
    while d <= b:
        if is_session(d):
            out.append(d)
        d += timedelta(days=1)
    return out


def previous_sessions(d: date, n: int) -> list[date]:
    """The n sessions strictly before d, oldest first."""
    out: list[date] = []
    cur = d
    while len(out) < n:
        cur -= timedelta(days=1)
        if is_session(cur):
            out.append(cur)
    return out[::-1]


def trial_end(t0: date) -> date:
    """T: the last session strictly before t0 + 1 year (Feb 29 maps to Feb 28)."""
    try:
        limit = t0.replace(year=t0.year + 1)
    except ValueError:
        limit = date(t0.year + 1, 2, 28)
    return previous_sessions(limit, 1)[0]

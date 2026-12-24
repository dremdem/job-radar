"""Calendar periods of the analytics reports, and the setting that picks their length.

A ``Period`` is a run of whole days: a week from Monday, two weeks from every second
Monday, or a calendar month. ``containing`` finds the period of a day, ``previous`` and
``current`` move along the calendar, ``length_of`` names the length of a period, and
``Period.bounds`` gives the two UTC instants the queries compare stored times with. Days
are days of the machine's local zone, like the times the UI shows; tests pass ``tz``.
``load_length`` and ``save_length`` keep the length chosen on the Settings page in
``AppSetting``. See docs/analytics.md#period.

Usage:
    import job_radar.analytics.periods as analytics_periods
"""

import dataclasses
import datetime as dt

import sqlalchemy.orm as sa_orm

import job_radar.models as models

# key -> label on the Settings page
LENGTHS = {"week": "Week", "two_weeks": "Two weeks", "month": "Month"}
DEFAULT_LENGTH = "week"
SETTINGS_KEY = "analytics"
# Two-week periods are counted from this Monday.
ANCHOR = dt.date(2024, 1, 1)
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_DAY = dt.timedelta(days=1)


@dataclasses.dataclass(frozen=True, order=True)
class Period:
    """A run of whole days a report covers: ``start`` is its first day, ``end`` the first
    day after it."""

    start: dt.date
    end: dt.date

    @property
    def last_day(self) -> dt.date:
        return self.end - _DAY

    @property
    def days(self) -> list[dt.date]:
        return [self.start + _DAY * n for n in range((self.end - self.start).days)]

    @property
    def label(self) -> str:
        """ "14-20 Dec 2026", "28 Dec 2026 - 3 Jan 2027", or "Dec 2026" for a whole month."""
        first, last = self.start, self.last_day
        if first.day == 1 and self.end.day == 1 and (self.end - first).days <= 31:
            return f"{_MONTHS[first.month - 1]} {first.year}"
        tail = f"{last.day} {_MONTHS[last.month - 1]} {last.year}"
        if first.year != last.year:
            return f"{first.day} {_MONTHS[first.month - 1]} {first.year} - {tail}"
        if first.month != last.month:
            return f"{first.day} {_MONTHS[first.month - 1]} - {tail}"
        return f"{first.day}-{tail}"

    def bounds(self, tz: dt.tzinfo | None = None) -> tuple[dt.datetime, dt.datetime]:
        """The period as two UTC instants: local midnight of ``start`` and of ``end``."""
        return _midnight(self.start, tz), _midnight(self.end, tz)

    def finished(self, now: dt.datetime | None = None, tz: dt.tzinfo | None = None) -> bool:
        return self.bounds(tz)[1] <= (now or dt.datetime.now(dt.UTC))


def _midnight(day: dt.date, tz: dt.tzinfo | None) -> dt.datetime:
    # A naive datetime is taken as local time by astimezone().
    local = dt.datetime.combine(day, dt.time(), tzinfo=tz)
    return local.astimezone(dt.UTC)


def local_day(moment: dt.datetime, tz: dt.tzinfo | None = None) -> dt.date:
    """The local day of a stored UTC time (naive from SQLite, or aware)."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=dt.UTC)
    return moment.astimezone(tz).date()


def valid(length: str) -> str:
    return length if length in LENGTHS else DEFAULT_LENGTH


def containing(length: str, day: dt.date) -> Period:
    """The period of this length that ``day`` falls into."""
    length = valid(length)
    if length == "month":
        start = day.replace(day=1)
        return Period(start, (start + _DAY * 32).replace(day=1))
    monday = day - _DAY * day.weekday()
    if length == "week":
        return Period(monday, monday + _DAY * 7)
    start = monday - _DAY * 7 * (((monday - ANCHOR).days // 7) % 2)
    return Period(start, start + _DAY * 14)


def previous(length: str, period: Period) -> Period:
    return containing(length, period.start - _DAY)


def current(length: str, now: dt.datetime | None = None, tz: dt.tzinfo | None = None) -> Period:
    return containing(length, local_day(now or dt.datetime.now(dt.UTC), tz))


def matches(length: str, period: Period) -> bool:
    """Whether ``period`` is a period of this length (stored reports keep every length)."""
    return containing(length, period.start) == period


def length_of(period: Period) -> str | None:
    """The length this period is a period of, ``None`` for any other run of days."""
    return next((length for length in LENGTHS if matches(length, period)), None)


def load_length(session: sa_orm.Session) -> str:
    row = session.get(models.AppSetting, SETTINGS_KEY)
    value = row.value.get("period") if row and isinstance(row.value, dict) else None
    return valid(value) if isinstance(value, str) else DEFAULT_LENGTH


def save_length(session: sa_orm.Session, length: str) -> None:
    row = session.get(models.AppSetting, SETTINGS_KEY) or models.AppSetting(key=SETTINGS_KEY)
    row.value = {"period": valid(length)}
    session.add(row)
    session.commit()

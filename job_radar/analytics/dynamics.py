"""The Dynamics section of the analytics report: the search over time, period by period.

``build`` gives the numbers of ``SERIES`` for the chosen period and the periods before
it, at most ``PERIODS`` and not earlier than the first vacancy, and the same numbers for
each day of the chosen period. The numbers are the ones Totals counts: taken from the
stored Totals report of a finished period, counted now for a period that has none. So
the section is live (it changes when the period before gets its report) but never counts
a number in its own way. Decisions of a period that ended before the action log started
are ``None``: not recorded, which is not zero.

The size of the To review queue (``QUEUE``) cannot be counted for a past day, so
``record`` writes the number of vacancies in each state down once a day
(``QueueSnapshot``); the server calls it on start and the sync as its last step.
``build`` reads those days back: the size of a period is the one of its last recorded
day, today's is counted now, a day nobody recorded is ``None``. See
docs/analytics.md#dynamics.

Usage:
    import job_radar.analytics.dynamics as analytics_dynamics
"""

import datetime as dt
import typing as t

import sqlalchemy as sa
import sqlalchemy.exc as sa_exc
import sqlalchemy.orm as sa_orm

import job_radar.analytics.periods as analytics_periods
import job_radar.analytics.totals as analytics_totals
import job_radar.models as models

# The numbers of Totals the section follows, in the order the page shows them.
SERIES = ("new", "decisions", "applications", "answers", "rejections")
# How many periods the section shows at most, the chosen one included.
PERIODS = 12
# The key of the size of the To review queue in the rows, and the state it counts.
QUEUE = "queue"
_TO_REVIEW = models.OpportunityState.NEW.value


def counts(session: sa_orm.Session) -> dict[str, int]:
    """How many vacancies are in each state now, by the state's value."""
    rows = session.execute(
        sa.select(models.Opportunity.state, sa.func.count()).group_by(models.Opportunity.state)
    )
    found = {state.value: 0 for state in models.OpportunityState}
    return found | {state.value: count for state, count in rows}


def record(
    session: sa_orm.Session, *, now: dt.datetime | None = None, tz: dt.tzinfo | None = None
) -> models.QueueSnapshot | None:
    """Write down how many vacancies are in each state today; a later call on the same
    day replaces the numbers. Nothing is written on a database without vacancies."""
    now = now or dt.datetime.now(dt.UTC)
    found = counts(session)
    if not any(found.values()):
        return None
    day = analytics_periods.local_day(now, tz)
    row = session.get(models.QueueSnapshot, day) or models.QueueSnapshot(day=day)
    row.counts = found
    row.recorded_at = now
    session.add(row)
    try:
        session.commit()
    except sa_exc.IntegrityError:
        # Another run (the server start and a sync at once) wrote the day first.
        session.rollback()
        return None
    return row


def recorded_since(session: sa_orm.Session) -> dt.date | None:
    """The first day the queue was recorded on."""
    return session.scalar(sa.select(sa.func.min(models.QueueSnapshot.day)))


def _sizes(session: sa_orm.Session, start: dt.date, end: dt.date) -> dict[dt.date, int]:
    """The recorded size of To review on the days from ``start`` to before ``end``."""
    rows = session.scalars(
        sa.select(models.QueueSnapshot).where(
            models.QueueSnapshot.day >= start, models.QueueSnapshot.day < end
        )
    )
    return {row.day: row.counts[_TO_REVIEW] for row in rows if _TO_REVIEW in row.counts}


def periods(
    session: sa_orm.Session, period: analytics_periods.Period, tz: dt.tzinfo | None = None
) -> list[analytics_periods.Period]:
    """The chosen period and the ones before it, oldest first: at most ``PERIODS``, from
    the period of the first vacancy on."""
    length = analytics_periods.length_of(period)
    first = session.scalar(sa.select(sa.func.min(models.Opportunity.created_at)))
    found = [period]
    if length is None or first is None:
        return found
    earliest = analytics_periods.containing(length, analytics_periods.local_day(first, tz))
    while len(found) < PERIODS:
        before = analytics_periods.previous(length, found[-1])
        if before < earliest:
            break
        found.append(before)
    return found[::-1]


def _stored(
    session: sa_orm.Session,
    wanted: list[analytics_periods.Period],
    now: dt.datetime,
    tz: dt.tzinfo | None,
) -> dict[analytics_periods.Period, dict[str, t.Any]]:
    """The stored Totals of the finished periods among ``wanted``, when the row holds
    what Totals counts now."""
    rows = session.scalars(
        sa.select(models.AnalyticsReport).where(
            models.AnalyticsReport.kind == analytics_totals.KEY,
            models.AnalyticsReport.period_start.in_([period.start for period in wanted]),
        )
    )
    found = {}
    for row in rows:
        period = analytics_periods.Period(row.period_start, row.period_end)
        current = row.version >= analytics_totals.VERSION
        if period in wanted and current and period.finished(now, tz):
            found[period] = row.data
    return found


def build(
    session: sa_orm.Session,
    period: analytics_periods.Period,
    tz: dt.tzinfo | None = None,
    *,
    now: dt.datetime | None = None,
) -> dict[str, t.Any]:
    """One row per period, oldest first and the chosen one last, and the chosen period by
    day, as JSON-ready data."""
    now = now or dt.datetime.now(dt.UTC)
    today = analytics_periods.local_day(now, tz)
    wanted = periods(session, period, tz)
    stored = _stored(session, wanted, now, tz)
    logged = analytics_totals.log_start(session, tz)
    sizes = _sizes(session, wanted[0].start, period.end)
    if wanted[0].start <= today < period.end:
        # Today is not over: its size is the one of this moment.
        sizes[today] = counts(session)[_TO_REVIEW]
    rows = []
    totals: dict[str, t.Any] = {}
    for one in wanted:
        totals = stored.get(one) or analytics_totals.build(session, one, tz)
        last = max((day for day in one.days if day in sizes), default=None)
        row = {
            "start": one.start.isoformat(),
            "end": one.end.isoformat(),
            "label": one.label,
            "stored": one in stored,
            "finished": one.finished(now, tz),
            QUEUE: sizes[last] if last else None,
            "queue_day": last.isoformat() if last else None,
        } | {key: totals[key] for key in SERIES}
        if logged is not None and one.end <= logged:
            # Nothing was logged then: the number is not known.
            row["decisions"] = None
        rows.append(row)
    by_day = {key: totals["by_day"][key] for key in SERIES}
    by_day[QUEUE] = [[day.isoformat(), sizes.get(day)] for day in period.days]
    since = recorded_since(session)
    return {
        "periods": rows,
        "by_day": by_day,
        "today": today.isoformat(),
        "queue_since": since.isoformat() if since else None,
    }

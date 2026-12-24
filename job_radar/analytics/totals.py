"""The Totals section of the analytics report: what happened in a period, by date.

``moments`` finds when each thing happened: the vacancies that arrived
(``opportunities.created_at``), the decisions made in the queue and not undone and the
ones that marked a vacancy interested (``user_actions``), the applications sent
(``history.sent``), the ones that got their first answer and their first interview step
in the period (``history.answers``), the rejections. ``build`` counts them, for the whole
period and for each of its days. The result is plain JSON, stored by
``analytics.reports`` under ``KEY`` for a finished period; ``VERSION`` is raised when the
numbers change. ``log_start`` is the day the decisions are logged from. See
docs/analytics.md#totals.

Usage:
    import job_radar.analytics.totals as analytics_totals
"""

import collections
import collections.abc as cabc
import datetime as dt
import typing as t

import sqlalchemy as sa
import sqlalchemy.orm as sa_orm

import job_radar.analytics.periods as analytics_periods
import job_radar.history.answers as history_answers
import job_radar.models as models

# key -> label, in the order the page shows them
NUMBERS = {
    "new": "New vacancies",
    "decisions": "Decisions",
    "interested": "Marked interested",
    "applications": "Applications",
    "answers": "First answers",
    "interviews": "First interview steps",
    "rejections": "Rejections",
}
# The section's key: the ``kind`` of its stored rows.
KEY = "totals"
# Raised when the numbers change, so stored reports are counted again
# (docs/analytics.md#when-a-report-is-built). 2: interested, answers, interviews.
# 3: an application is also a vacancy marked applied (#117). 4: every number by day.
VERSION = 4


def log_start(session: sa_orm.Session, tz: dt.tzinfo | None = None) -> dt.date | None:
    """The day of the first logged decision: Decisions and Marked interested are 0 before
    it, because the action log did not exist."""
    first = session.scalar(sa.select(sa.func.min(models.UserAction.created_at)))
    return analytics_periods.local_day(first, tz) if first else None


def moments(
    session: sa_orm.Session, period: analytics_periods.Period, tz: dt.tzinfo | None = None
) -> dict[str, list[dt.datetime]]:
    """When each thing of ``NUMBERS`` happened inside the period, by its key."""
    start, end = period.bounds(tz)

    def times(column: t.Any) -> list[dt.datetime]:
        return list(session.scalars(sa.select(column).where(column >= start, column < end)))

    def inside(answers: cabc.Iterable[history_answers.Answer | None]) -> list[dt.datetime]:
        return [answer.at for answer in answers if answer is not None and start <= answer.at < end]

    actions = session.execute(
        sa.select(models.UserAction.created_at, models.UserAction.to_state).where(
            models.UserAction.created_at >= start,
            models.UserAction.created_at < end,
            models.UserAction.undone_at.is_(None),
        )
    ).all()
    # An answer is dated by itself, so every application sent before the period ended
    # can get its first one here.
    outcomes = history_answers.outcomes(session, until=end)
    return {
        "new": times(models.Opportunity.created_at),
        "decisions": [at for at, _ in actions],
        "interested": [at for at, state in actions if state == models.OpportunityState.INTERESTED],
        "applications": [outcome.applied_at for outcome in outcomes if outcome.applied_at >= start],
        "answers": inside(outcome.first for outcome in outcomes),
        "interviews": inside(outcome.first_of(history_answers.INTERVIEW) for outcome in outcomes),
        "rejections": times(models.Rejection.rejected_at),
    }


def build(
    session: sa_orm.Session, period: analytics_periods.Period, tz: dt.tzinfo | None = None
) -> dict[str, t.Any]:
    """Every number of ``NUMBERS`` for the period, and under ``by_day`` the same numbers
    as [day, count] for each of its days, as JSON-ready data."""
    found = moments(session, period, tz)
    by_day = {}
    for key, times in found.items():
        per_day = collections.Counter(analytics_periods.local_day(at, tz) for at in times)
        by_day[key] = [[day.isoformat(), per_day.get(day, 0)] for day in period.days]
    return {key: len(found[key]) for key in NUMBERS} | {"by_day": by_day}

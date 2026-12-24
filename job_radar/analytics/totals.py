"""The Totals section of the analytics report: what happened in a period, by date.

``build`` counts the vacancies that arrived (``opportunities.created_at``), the decisions
made in the queue and not undone and the ones that marked a vacancy interested
(``user_actions``), the confirmed applications, the applications that got their first
answer and their first interview step in the period (``history.answers``), the
rejections, and how many vacancies arrived on each day. The result is plain JSON, stored
by ``analytics.reports`` for a finished period; ``VERSION`` is raised when the numbers
change. ``log_start`` is the day the decisions are logged from. See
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
# Raised when the numbers change, so stored reports are counted again
# (docs/analytics.md#when-a-report-is-built). 2: interested, answers, interviews.
VERSION = 2


def _count(session: sa_orm.Session, column: t.Any, bounds: tuple, *where: t.Any) -> int:
    start, end = bounds
    query = sa.select(sa.func.count()).where(column >= start, column < end, *where)
    return session.scalar(query) or 0


def _first_in(bounds: tuple, answers: cabc.Iterable[history_answers.Answer | None]) -> int:
    start, end = bounds
    return sum(answer is not None and start <= answer.at < end for answer in answers)


def log_start(session: sa_orm.Session, tz: dt.tzinfo | None = None) -> dt.date | None:
    """The day of the first logged decision: Decisions and Marked interested are 0 before
    it, because the action log did not exist."""
    first = session.scalar(sa.select(sa.func.min(models.UserAction.created_at)))
    return analytics_periods.local_day(first, tz) if first else None


def build(
    session: sa_orm.Session, period: analytics_periods.Period, tz: dt.tzinfo | None = None
) -> dict[str, t.Any]:
    """The counts and the new vacancies per day, as JSON-ready data."""
    bounds = period.bounds(tz)
    created = session.scalars(
        sa.select(models.Opportunity.created_at).where(
            models.Opportunity.created_at >= bounds[0], models.Opportunity.created_at < bounds[1]
        )
    ).all()
    per_day = collections.Counter(analytics_periods.local_day(at, tz) for at in created)
    confirmed = models.Application.review == models.ApplicationReview.CONFIRMED
    kept = models.UserAction.undone_at.is_(None)
    # An answer is dated by itself, so every application sent before the period ended
    # can get its first one here.
    outcomes = history_answers.outcomes(
        session,
        session.scalars(
            sa.select(models.Application).where(
                models.Application.applied_at < bounds[1], confirmed
            )
        ).all(),
    )
    return {
        "new": len(created),
        "decisions": _count(session, models.UserAction.created_at, bounds, kept),
        "interested": _count(
            session,
            models.UserAction.created_at,
            bounds,
            kept,
            models.UserAction.to_state == models.OpportunityState.INTERESTED,
        ),
        "applications": _count(session, models.Application.applied_at, bounds, confirmed),
        "answers": _first_in(bounds, (outcome.first for outcome in outcomes)),
        "interviews": _first_in(
            bounds, (outcome.first_of(history_answers.INTERVIEW) for outcome in outcomes)
        ),
        "rejections": _count(session, models.Rejection.rejected_at, bounds),
        "new_by_day": [[day.isoformat(), per_day.get(day, 0)] for day in period.days],
    }

"""The Totals section of the analytics report: four counts for a period.

``build`` counts the vacancies that arrived (``opportunities.created_at``), the decisions
made in the queue and not undone (``user_actions``), the confirmed applications and the
rejections, and how many vacancies arrived on each day. The result is plain JSON, stored
by ``analytics.reports`` for a finished period. See docs/analytics.md#totals.

Usage:
    import job_radar.analytics.totals as analytics_totals
"""

import collections
import datetime as dt
import typing as t

import sqlalchemy as sa
import sqlalchemy.orm as sa_orm

import job_radar.analytics.periods as analytics_periods
import job_radar.models as models

# key -> label, in the order the page shows them
NUMBERS = {
    "new": "New vacancies",
    "decisions": "Decisions",
    "applications": "Applications",
    "rejections": "Rejections",
}


def _count(session: sa_orm.Session, column: t.Any, bounds: tuple, *where: t.Any) -> int:
    start, end = bounds
    query = sa.select(sa.func.count()).where(column >= start, column < end, *where)
    return session.scalar(query) or 0


def build(
    session: sa_orm.Session, period: analytics_periods.Period, tz: dt.tzinfo | None = None
) -> dict[str, t.Any]:
    """The four counts and the new vacancies per day, as JSON-ready data."""
    bounds = period.bounds(tz)
    created = session.scalars(
        sa.select(models.Opportunity.created_at).where(
            models.Opportunity.created_at >= bounds[0], models.Opportunity.created_at < bounds[1]
        )
    ).all()
    per_day = collections.Counter(analytics_periods.local_day(at, tz) for at in created)
    confirmed = models.Application.review == models.ApplicationReview.CONFIRMED
    return {
        "new": len(created),
        "decisions": _count(
            session, models.UserAction.created_at, bounds, models.UserAction.undone_at.is_(None)
        ),
        "applications": _count(session, models.Application.applied_at, bounds, confirmed),
        "rejections": _count(session, models.Rejection.rejected_at, bounds),
        "new_by_day": [[day.isoformat(), per_day.get(day, 0)] for day in period.days],
    }

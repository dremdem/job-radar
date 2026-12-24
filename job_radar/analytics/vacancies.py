"""The Vacancies section of the analytics report: how far the vacancies that arrived in a
period went.

``build`` takes the vacancies created inside the period and counts them by where they
stand now: arrived, passed the auto-ignore, reviewed by hand, interested, applied, each
a part of the stage before, plus the ones that fell out (auto-ignored, ignored by hand)
and the ones still to review. ``listing`` gives the vacancies behind one of these
numbers, for the list the page links to. A vacancy moves on long after it arrived, so
the section is live: counted from the data as it is now and never stored. See
docs/analytics.md#vacancies-of-the-period.

Usage:
    import job_radar.analytics.vacancies as analytics_vacancies
"""

import collections
import datetime as dt
import typing as t

import sqlalchemy as sa
import sqlalchemy.orm as sa_orm

import job_radar.analytics.periods as analytics_periods
import job_radar.models as models

_STATE = models.OpportunityState
# The stages of the funnel, widest first: key -> (label, the states a vacancy of this
# stage can be in now). Each stage holds the states of the next one.
STAGES: dict[str, tuple[str, tuple[models.OpportunityState, ...]]] = {
    "arrived": ("Arrived", tuple(_STATE)),
    "passed": (
        "Passed auto-ignore",
        (_STATE.NEW, _STATE.INTERESTED, _STATE.IGNORE, _STATE.APPLIED),
    ),
    "reviewed": ("Reviewed by hand", (_STATE.INTERESTED, _STATE.IGNORE, _STATE.APPLIED)),
    "interested": ("Interested", (_STATE.INTERESTED, _STATE.APPLIED)),
    "applied": ("Applied", (_STATE.APPLIED,)),
}
# Where the others are: key -> (label, states).
OUTSIDE: dict[str, tuple[str, tuple[models.OpportunityState, ...]]] = {
    "auto_ignored": ("Auto-ignored", (_STATE.AUTO_IGNORE,)),
    "to_review": ("Still to review", (_STATE.NEW,)),
    "ignored": ("Ignored by hand", (_STATE.IGNORE,)),
}
GROUPS = STAGES | OUTSIDE


def _arrived(period: analytics_periods.Period, tz: dt.tzinfo | None) -> tuple[t.Any, t.Any]:
    start, end = period.bounds(tz)
    return models.Opportunity.created_at >= start, models.Opportunity.created_at < end


def build(
    session: sa_orm.Session, period: analytics_periods.Period, tz: dt.tzinfo | None = None
) -> dict[str, t.Any]:
    """The count of every stage and of every group outside the funnel, by key."""
    per_state: collections.Counter[models.OpportunityState] = collections.Counter()
    for state, count in session.execute(
        sa.select(models.Opportunity.state, sa.func.count())
        .where(*_arrived(period, tz))
        .group_by(models.Opportunity.state)
    ):
        per_state[state] = count
    return {key: sum(per_state[state] for state in states) for key, (_, states) in GROUPS.items()}


def listing(
    session: sa_orm.Session,
    period: analytics_periods.Period,
    group: str,
    tz: dt.tzinfo | None = None,
) -> list[models.Opportunity]:
    """The vacancies behind one number of the section, newest first. ``group`` is a key
    of ``GROUPS``."""
    _, states = GROUPS[group]
    return list(
        session.scalars(
            sa.select(models.Opportunity)
            .options(sa_orm.joinedload(models.Opportunity.company))
            .where(*_arrived(period, tz), models.Opportunity.state.in_(states))
            .order_by(models.Opportunity.created_at.desc(), models.Opportunity.id.desc())
        )
    )

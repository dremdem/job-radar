"""The applications you sent, whichever way Job Radar learned about them.

An application leaves up to two records: a confirmed ``Application`` row (from a
confirmation mail, an hh.ru notice or a vacancy added by hand as applied) and a vacancy
you marked **applied** in the queue. Many have only one of them: hh.ru and most company
sites confirm nothing, and most confirmation mail is not linked to a vacancy. ``sent``
puts both kinds into one list of ``Sent`` and joins the two records of one application,
so it is counted once: by the vacancy the row is linked to, else by the same company and
a close date (``JOIN_DAYS``; an hh.ru notice, which comes long after, looks back
``HH_JOIN_DAYS``). The analytics count applications from here
(docs/analytics.md#what-an-application-is).

Usage:
    import job_radar.history.sent as history_sent
"""

import collections
import dataclasses
import datetime as dt

import sqlalchemy as sa
import sqlalchemy.orm as sa_orm

import job_radar.models as models
import job_radar.review.applied_duplicates as review_applied_duplicates

# How far apart a confirmation and the mark of the same application can be.
JOIN_DAYS = 7
# An hh.ru notice (a rejection, "position closed") comes this long after the mark at most.
HH_JOIN_DAYS = 90
# Where an application is known from.
MAIL = "mail"
QUEUE = "queue"
BOTH = "both"


def _utc(value: dt.datetime) -> dt.datetime:
    # SQLite drops tzinfo; everything stored is UTC.
    return value if value.tzinfo else value.replace(tzinfo=dt.UTC)


@dataclasses.dataclass
class _Mark:
    """A vacancy in the Applied state and when it was marked; ``dated`` is False when
    nothing says when (it was created already applied)."""

    opportunity: models.Opportunity
    at: dt.datetime
    dated: bool


@dataclasses.dataclass
class Sent:
    """One application you sent: the confirmed ``Application`` row, the vacancy marked
    applied, or both when they are the same application."""

    company_id: int
    at: dt.datetime
    application: models.Application | None = None
    opportunity: models.Opportunity | None = None
    # False when nothing says when it was sent: an hh.ru application known only from a
    # later notice (docs/hh.md), a vacancy that became applied on its own.
    date_known: bool = True
    # The vacancy was marked applied (it can also be set by a row linked to a vacancy).
    marked: bool = False

    @property
    def known_from(self) -> str:
        if self.application is None:
            return QUEUE
        return BOTH if self.marked else MAIL

    @property
    def opportunity_id(self) -> int | None:
        if self.opportunity is not None:
            return self.opportunity.id
        return self.application.opportunity_id if self.application else None

    @property
    def cv(self) -> str | None:
        """The CV that went out with it, when the vacancy marked applied has one on
        record (docs/cv.md#what-went-out-with-an-application); ``None``: unknown."""
        return self.opportunity.cv_sent if self.opportunity is not None else None

    @property
    def role(self) -> str:
        if self.application is not None and self.application.role:
            return self.application.role
        return self.opportunity.title if self.opportunity else ""

    @property
    def company(self) -> models.Company:
        source = self.application if self.application is not None else self.opportunity
        return source.company


def _marks(session: sa_orm.Session) -> dict[int, list[_Mark]]:
    """The vacancies in the Applied state by company, with the day you marked them.

    The day is your last logged decision when that decision was "applied"; without any
    logged decision (the log is younger than the vacancy) it is the state change. A
    vacancy that became applied on its own, after an hh.ru notice or a confirmation
    mail, has no such day."""
    latest: dict[int, tuple[models.OpportunityState, dt.datetime]] = {}
    for opportunity_id, to_state, created_at in session.execute(
        sa.select(
            models.UserAction.opportunity_id,
            models.UserAction.to_state,
            models.UserAction.created_at,
        )
        .where(models.UserAction.undone_at.is_(None))
        .order_by(models.UserAction.created_at, models.UserAction.id)
    ):
        latest[opportunity_id] = (to_state, created_at)
    found: dict[int, list[_Mark]] = collections.defaultdict(list)
    for opportunity in session.scalars(
        sa.select(models.Opportunity)
        .options(sa_orm.joinedload(models.Opportunity.company))
        .where(models.Opportunity.state == models.OpportunityState.APPLIED)
    ):
        to_state, decided = latest.get(opportunity.id, (None, None))
        if to_state is models.OpportunityState.APPLIED:
            at = decided
        elif to_state is None:
            at = opportunity.state_changed_at
        else:
            # your last decision was another one: the state was set for you later
            at = None
        found[opportunity.company_id].append(
            _Mark(opportunity, _utc(at or opportunity.created_at), dated=at is not None)
        )
    return found


def _near(application: models.Application, marks: list[_Mark]) -> _Mark | None:
    """The mark this unlinked row is the confirmation of, if any: a dated one close
    enough, the same title first, then the nearest."""
    applied = _utc(application.applied_at)
    if application.source is models.ApplicationSource.HH:
        # the notice comes after the application, never before
        after, before = dt.timedelta(days=1), dt.timedelta(days=HH_JOIN_DAYS)
    else:
        after = before = dt.timedelta(days=JOIN_DAYS)
    close = [mark for mark in marks if mark.dated and -after <= applied - mark.at <= before]
    title = review_applied_duplicates.same_title(application.role or "")
    return min(
        close,
        key=lambda mark: (
            review_applied_duplicates.same_title(mark.opportunity.title) != title,
            abs(applied - mark.at),
        ),
        default=None,
    )


def _joined(application: models.Application, mark: _Mark) -> Sent:
    """One application known from both records. The confirmation says when it was sent;
    an hh.ru notice does not, so there the mark does."""
    if application.source is not models.ApplicationSource.HH:
        at, known = _utc(application.applied_at), True
    elif mark.dated:
        at, known = mark.at, True
    else:
        at, known = _utc(application.applied_at), False
    return Sent(application.company_id, at, application, mark.opportunity, known, marked=True)


def sent(
    session: sa_orm.Session, since: dt.datetime | None = None, until: dt.datetime | None = None
) -> list[Sent]:
    """Every application sent, oldest first; with bounds, the ones dated from ``since``
    up to ``until`` (not included)."""
    marks = _marks(session)
    rows: dict[int, list[models.Application]] = collections.defaultdict(list)
    for application in session.scalars(
        sa.select(models.Application)
        .options(sa_orm.joinedload(models.Application.company))
        .where(models.Application.review == models.ApplicationReview.CONFIRMED)
        .order_by(models.Application.applied_at, models.Application.id)
    ):
        rows[application.company_id].append(application)
    found: list[Sent] = []
    for company_id in rows.keys() | marks.keys():
        free = list(marks.get(company_id, []))
        pairs: dict[int, _Mark] = {}
        # first the rows that name their vacancy, then the unlinked ones by date
        for application in rows.get(company_id, []):
            mark = next((m for m in free if m.opportunity.id == application.opportunity_id), None)
            if mark is not None:
                pairs[application.id] = mark
                free.remove(mark)
        for application in rows.get(company_id, []):
            if application.id in pairs or application.opportunity_id is not None:
                continue
            mark = _near(application, free)
            if mark is not None:
                pairs[application.id] = mark
                free.remove(mark)
        for application in rows.get(company_id, []):
            if application.id in pairs:
                found.append(_joined(application, pairs[application.id]))
            else:
                found.append(
                    Sent(
                        company_id,
                        _utc(application.applied_at),
                        application,
                        date_known=application.source is not models.ApplicationSource.HH,
                    )
                )
        found += [
            Sent(
                company_id,
                mark.at,
                opportunity=mark.opportunity,
                date_known=mark.dated,
                marked=True,
            )
            for mark in free
        ]
    found.sort(key=lambda one: (one.at, one.company_id, one.opportunity_id or 0))
    return [
        one
        for one in found
        if (since is None or one.at >= since) and (until is None or one.at < until)
    ]

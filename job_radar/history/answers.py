"""What a company answered to an application, and what became of each application.

An ``Answer`` is a dated sign from the company after you applied: a rejection
(``Rejection``), an interview step (mail labelled ``interview``; a call, interview, test
task or offer you added as an event) or a plain reply (mail labelled
``recruiter_outreach``, or that event). ``company_answers`` collects them per company;
``outcomes`` gives each application you sent (``history.sent``) the answers that came on
or after it and before the company's next application, as an ``Outcome`` with the first
answer and the days it took. The analytics count from here
(docs/analytics.md#applications-of-the-period), so "an answer" means one thing
everywhere.

Usage:
    import job_radar.history.answers as history_answers
"""

import collections
import collections.abc as cabc
import dataclasses
import datetime as dt

import sqlalchemy as sa
import sqlalchemy.orm as sa_orm

import job_radar.history.sent as history_sent
import job_radar.models as models

REJECTION = "rejection"
INTERVIEW = "interview"
REPLY = "reply"
# Mail labels that are an answer. A rejection in mail is a Rejection row already;
# "viewed" (LinkedIn says the company opened the application) is not an answer.
_MAIL = {"interview": INTERVIEW, "recruiter_outreach": REPLY}
# Events added by hand. "applied" and "rejection" become an Application and a Rejection.
_EVENTS = {
    "call": INTERVIEW,
    "interview": INTERVIEW,
    "test_task": INTERVIEW,
    "offer": INTERVIEW,
    "recruiter_outreach": REPLY,
}
# Mail linked to a company only by its name in the subject is a guess: not counted.
_EXACT = "exact"


@dataclasses.dataclass(frozen=True, order=True)
class Answer:
    """One dated answer of a company: a rejection, an interview step or a reply."""

    at: dt.datetime
    kind: str


@dataclasses.dataclass
class Outcome:
    """An application you sent with the answers that belong to it, oldest first."""

    sent: history_sent.Sent
    answers: list[Answer]

    @property
    def applied_at(self) -> dt.datetime:
        return self.sent.at

    @property
    def first(self) -> Answer | None:
        return self.answers[0] if self.answers else None

    def first_of(self, kind: str) -> Answer | None:
        """The first answer of this kind, if any."""
        return next((answer for answer in self.answers if answer.kind == kind), None)

    @property
    def interview(self) -> bool:
        return self.first_of(INTERVIEW) is not None

    @property
    def rejected(self) -> bool:
        return self.first_of(REJECTION) is not None

    @property
    def date_known(self) -> bool:
        """hh.ru sends nothing when you apply: an application known only from its notice
        is dated by that notice, so the time to its answer is unknown (docs/hh.md)."""
        return self.sent.date_known

    @property
    def days(self) -> int | None:
        """Whole days from the application to the first answer; None without an answer or
        without a known application date."""
        if self.first is None or not self.date_known:
            return None
        return (self.first.at - self.applied_at).days

    def waiting_days(self, now: dt.datetime) -> int | None:
        """Whole days without any answer so far; None once there is one."""
        return None if self.answers else (now - self.applied_at).days


def _utc(value: dt.datetime) -> dt.datetime:
    # SQLite drops tzinfo; everything stored is UTC.
    return value if value.tzinfo else value.replace(tzinfo=dt.UTC)


def company_answers(
    session: sa_orm.Session, company_ids: cabc.Collection[int] | None = None
) -> dict[int, list[Answer]]:
    """Every answer of these companies (of every company without ``company_ids``), oldest
    first, by company id."""
    found: dict[int, list[Answer]] = collections.defaultdict(list)
    if company_ids is not None and not company_ids:
        return found

    def of(column: sa_orm.InstrumentedAttribute) -> sa.ColumnElement[bool]:
        return sa.true() if company_ids is None else column.in_(company_ids)

    for company_id, at in session.execute(
        sa.select(models.Rejection.company_id, models.Rejection.rejected_at).where(
            of(models.Rejection.company_id)
        )
    ):
        found[company_id].append(Answer(_utc(at), REJECTION))
    for company_id, at, label in session.execute(
        sa.select(
            models.EmailMessage.company_id,
            models.EmailMessage.sent_at,
            models.EmailMessage.detected_event,
        ).where(
            of(models.EmailMessage.company_id),
            models.EmailMessage.detected_event.in_(_MAIL),
            models.EmailMessage.direction == models.EmailDirection.IN,
            models.EmailMessage.company_match == _EXACT,
            models.EmailMessage.hidden_at.is_(None),
        )
    ):
        found[company_id].append(Answer(_utc(at), _MAIL[label]))
    for company_id, at, kind in session.execute(
        sa.select(
            models.CompanyEvent.company_id, models.CompanyEvent.at, models.CompanyEvent.kind
        ).where(
            of(models.CompanyEvent.company_id),
            models.CompanyEvent.kind.in_(_EVENTS),
        )
    ):
        found[company_id].append(Answer(_utc(at), _EVENTS[kind]))
    for answers in found.values():
        answers.sort()
    return found


def outcomes(
    session: sa_orm.Session, since: dt.datetime | None = None, until: dt.datetime | None = None
) -> list[Outcome]:
    """What became of each application sent from ``since`` up to ``until`` (of every
    application without bounds), oldest first.

    An answer belongs to the company's latest application sent on or before it, so two
    applications to one company never share an answer."""
    every = history_sent.sent(session)
    chosen = [
        one
        for one in every
        if (since is None or one.at >= since) and (until is None or one.at < until)
    ]
    # Without a lower bound nearly every company is in: ask for all of them at once.
    answers = company_answers(
        session, None if since is None else {one.company_id for one in chosen}
    )
    dates: dict[int, list[dt.datetime]] = collections.defaultdict(list)
    for one in every:
        dates[one.company_id].append(one.at)
    found = []
    for one in chosen:
        until_next = min((at for at in dates[one.company_id] if at > one.at), default=None)
        own = [
            answer
            for answer in answers.get(one.company_id, [])
            if answer.at >= one.at and (until_next is None or answer.at < until_next)
        ]
        found.append(Outcome(one, own))
    return found

"""What a company answered to an application, and what became of each application.

An ``Answer`` is a dated sign from the company after you applied: a rejection
(``Rejection``), an interview step (mail labelled ``interview``; a call, interview, test
task or offer you added as an event) or a plain reply (mail labelled
``recruiter_outreach``, or that event). ``company_answers`` collects them per company;
``outcomes`` gives each application the answers that came on or after it and before the
company's next application, as an ``Outcome`` with the first answer and the days it took.
The analytics count from here (docs/analytics.md#applications-of-the-period), so "an
answer" means one thing everywhere.

Usage:
    import job_radar.history.answers as history_answers
"""

import collections
import collections.abc as cabc
import dataclasses
import datetime as dt

import sqlalchemy as sa
import sqlalchemy.orm as sa_orm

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
    """An application with the answers that belong to it, oldest first."""

    application: models.Application
    answers: list[Answer]

    @property
    def applied_at(self) -> dt.datetime:
        return _utc(self.application.applied_at)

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
        """hh.ru sends nothing when you apply: such an application is dated by the first
        notice about it, so the time to its answer is unknown (docs/hh.md)."""
        return self.application.source is not models.ApplicationSource.HH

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
    session: sa_orm.Session, company_ids: cabc.Collection[int]
) -> dict[int, list[Answer]]:
    """Every answer of these companies, oldest first, by company id."""
    found: dict[int, list[Answer]] = collections.defaultdict(list)
    if not company_ids:
        return found
    for company_id, at in session.execute(
        sa.select(models.Rejection.company_id, models.Rejection.rejected_at).where(
            models.Rejection.company_id.in_(company_ids)
        )
    ):
        found[company_id].append(Answer(_utc(at), REJECTION))
    for company_id, at, label in session.execute(
        sa.select(
            models.EmailMessage.company_id,
            models.EmailMessage.sent_at,
            models.EmailMessage.detected_event,
        ).where(
            models.EmailMessage.company_id.in_(company_ids),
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
            models.CompanyEvent.company_id.in_(company_ids),
            models.CompanyEvent.kind.in_(_EVENTS),
        )
    ):
        found[company_id].append(Answer(_utc(at), _EVENTS[kind]))
    for answers in found.values():
        answers.sort()
    return found


def outcomes(
    session: sa_orm.Session, applications: cabc.Sequence[models.Application]
) -> list[Outcome]:
    """What became of each of these applications, in the order given.

    An answer belongs to the company's latest confirmed application sent on or before it,
    so two applications to one company never share an answer."""
    company_ids = {application.company_id for application in applications}
    answers = company_answers(session, company_ids)
    sent: dict[int, list[dt.datetime]] = collections.defaultdict(list)
    if company_ids:
        for company_id, at in session.execute(
            sa.select(models.Application.company_id, models.Application.applied_at).where(
                models.Application.company_id.in_(company_ids),
                models.Application.review == models.ApplicationReview.CONFIRMED,
            )
        ):
            sent[company_id].append(_utc(at))
    found = []
    for application in applications:
        applied = _utc(application.applied_at)
        later = [at for at in sent[application.company_id] if at > applied]
        until = min(later) if later else None
        own = [
            answer
            for answer in answers.get(application.company_id, [])
            if answer.at >= applied and (until is None or answer.at < until)
        ]
        found.append(Outcome(application, own))
    return found

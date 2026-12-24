"""Tests for job_radar.history.answers: what counts as a company's answer and which
application it belongs to (docs/analytics.md#applications-of-the-period).
"""

import datetime as dt

import job_radar.dedup as dedup
import job_radar.history.answers as history_answers
import job_radar.models as models


def at(text: str) -> dt.datetime:
    return dt.datetime.fromisoformat(text).replace(tzinfo=dt.UTC)


def applied(session, company: str, when: str, **extra) -> models.Application:
    application = models.Application(
        company=dedup.get_or_create_company(session, company), applied_at=at(when), **extra
    )
    session.add(application)
    session.flush()
    return application


def rejection(session, company: str, when: str) -> None:
    session.add(
        models.Rejection(
            company=dedup.get_or_create_company(session, company),
            source=models.RejectionSource.MANUAL,
            rejected_at=at(when),
        )
    )


def event(session, company: str, kind: str, when: str) -> None:
    session.add(
        models.CompanyEvent(
            company_id=dedup.get_or_create_company(session, company).id, kind=kind, at=at(when)
        )
    )


_MAIL = 0


def mail(session, company: str, label: str, when: str, **extra) -> None:
    global _MAIL
    _MAIL += 1
    fields = {
        "direction": models.EmailDirection.IN,
        "company_match": "exact",
        "from_addr": "anna@example.com",
        "to_addr": "me@example.com",
    } | extra
    session.add(
        models.EmailMessage(
            gmail_message_id=f"m{_MAIL}",
            gmail_thread_id=f"t{_MAIL}",
            sent_at=at(when),
            detected_event=label,
            company_id=dedup.get_or_create_company(session, company).id,
            **fields,
        )
    )


def outcome(session, application) -> history_answers.Outcome:
    session.flush()
    return next(
        found
        for found in history_answers.outcomes(session)
        if found.sent.application is application
    )


def test_no_answer(session):
    found = outcome(session, applied(session, "Acme", "2026-12-01T10:00:00"))
    assert found.answers == [] and found.first is None and found.days is None
    assert not found.interview and not found.rejected
    assert found.waiting_days(at("2026-12-12T09:00:00")) == 10


def test_a_rejection_is_an_answer(session):
    application = applied(session, "Acme", "2026-12-01T10:00:00")
    rejection(session, "Acme", "2026-12-05T12:00:00")
    found = outcome(session, application)
    assert found.first.kind == history_answers.REJECTION
    assert found.rejected and not found.interview
    assert found.days == 4
    assert found.waiting_days(at("2026-12-12T09:00:00")) is None


def test_interview_steps_from_mail_and_from_events(session):
    for n, (source, kind) in enumerate(
        [
            ("mail", "interview"),
            ("event", "call"),
            ("event", "interview"),
            ("event", "test_task"),
            ("event", "offer"),
        ]
    ):
        company = f"Company {n}"
        application = applied(session, company, "2026-12-01T10:00:00")
        if source == "mail":
            mail(session, company, kind, "2026-12-03T10:00:00")
        else:
            event(session, company, kind, "2026-12-03T10:00:00")
        found = outcome(session, application)
        assert found.interview and found.first.kind == history_answers.INTERVIEW, kind
        assert found.days == 2


def test_a_recruiter_writing_back_is_a_reply(session):
    application = applied(session, "Acme", "2026-12-01T10:00:00")
    mail(session, "Acme", "recruiter_outreach", "2026-12-02T10:00:00")
    other = applied(session, "Globex", "2026-12-01T10:00:00")
    event(session, "Globex", "recruiter_outreach", "2026-12-02T10:00:00")
    for found in (outcome(session, application), outcome(session, other)):
        assert found.first.kind == history_answers.REPLY
        assert not found.interview and not found.rejected


def test_what_is_not_an_answer(session):
    application = applied(session, "Acme", "2026-12-01T10:00:00")
    # LinkedIn says the application was viewed; unlabelled mail; an "other" event
    mail(session, "Acme", "viewed", "2026-12-02T10:00:00")
    mail(session, "Acme", "other", "2026-12-02T10:00:00")
    event(session, "Acme", "other", "2026-12-02T10:00:00")
    # your own mail to them, mail matched only by the company name, hidden mail
    mail(session, "Acme", "interview", "2026-12-02T10:00:00", direction=models.EmailDirection.OUT)
    mail(session, "Acme", "interview", "2026-12-02T10:00:00", company_match="probable")
    mail(session, "Acme", "interview", "2026-12-02T10:00:00", hidden_at=at("2026-12-03T00:00:00"))
    # the Chrome fill's mark in the history
    event(session, "Acme", models.FILL_PROBLEM, "2026-12-02T10:00:00")
    assert outcome(session, application).answers == []


def test_what_came_before_the_application_is_not_its_answer(session):
    rejection(session, "Acme", "2026-11-20T10:00:00")
    mail(session, "Acme", "recruiter_outreach", "2026-11-25T10:00:00")
    assert outcome(session, applied(session, "Acme", "2026-12-01T10:00:00")).answers == []


def test_the_first_answer_is_the_earliest_one(session):
    application = applied(session, "Acme", "2026-12-01T10:00:00")
    rejection(session, "Acme", "2026-12-20T10:00:00")
    event(session, "Acme", "interview", "2026-12-10T10:00:00")
    mail(session, "Acme", "recruiter_outreach", "2026-12-04T10:00:00")
    found = outcome(session, application)
    assert [a.kind for a in found.answers] == ["reply", "interview", "rejection"]
    assert found.days == 3 and found.interview and found.rejected


def test_an_answer_belongs_to_the_latest_application_before_it(session):
    first = applied(session, "Acme", "2026-10-01T10:00:00")
    rejection(session, "Acme", "2026-10-10T10:00:00")
    second = applied(session, "Acme", "2026-12-01T10:00:00")
    event(session, "Acme", "interview", "2026-12-05T10:00:00")
    old, new = outcome(session, first), outcome(session, second)
    assert [a.kind for a in old.answers] == ["rejection"]
    assert [a.kind for a in new.answers] == ["interview"]


def test_a_suggested_application_does_not_take_answers_away(session):
    first = applied(session, "Acme", "2026-10-01T10:00:00")
    applied(session, "Acme", "2026-10-05T10:00:00", review=models.ApplicationReview.SUGGESTED)
    rejection(session, "Acme", "2026-10-10T10:00:00")
    assert outcome(session, first).rejected


def test_an_hh_application_has_no_known_date(session):
    application = applied(
        session, "Acme", "2026-12-05T10:00:00", source=models.ApplicationSource.HH
    )
    rejection(session, "Acme", "2026-12-05T10:00:00")
    found = outcome(session, application)
    assert found.rejected and found.days is None and not found.date_known


def test_other_companies_do_not_mix(session):
    application = applied(session, "Acme", "2026-12-01T10:00:00")
    rejection(session, "Globex", "2026-12-05T10:00:00")
    assert outcome(session, application).answers == []


def test_bounds_choose_the_applications_by_their_date(session):
    assert history_answers.outcomes(session) == []
    applied(session, "Acme", "2026-11-30T23:59:59")
    inside = applied(session, "Globex", "2026-12-01T00:00:00")
    applied(session, "Initech", "2026-12-08T00:00:00")
    rejection(session, "Globex", "2026-12-20T10:00:00")
    session.flush()
    (found,) = history_answers.outcomes(
        session, at("2026-12-01T00:00:00"), at("2026-12-08T00:00:00")
    )
    # the answer came after the bounds: it still belongs to its application
    assert found.sent.application is inside and found.rejected
    assert len(history_answers.outcomes(session, until=at("2026-12-08T00:00:00"))) == 2


def marked(session, company: str, title: str, when: str) -> models.Opportunity:
    opportunity = models.Opportunity(
        title=title,
        company=dedup.get_or_create_company(session, company),
        state=models.OpportunityState.APPLIED,
        created_at=at(when) - dt.timedelta(days=1),
        state_changed_at=at(when),
    )
    session.add(opportunity)
    session.flush()
    return opportunity


def test_a_vacancy_marked_applied_gets_answers_like_any_application(session):
    """hh.ru and most company sites confirm nothing: the mark in the queue is all there
    is, and the answer still has to find its application (#117)."""
    vacancy = marked(session, "Acme", "Backend Engineer", "2026-12-01T10:00:00")
    rejection(session, "Acme", "2026-12-04T12:00:00")
    session.flush()
    (found,) = history_answers.outcomes(session)
    assert found.sent.opportunity is vacancy and found.sent.application is None
    assert found.rejected and found.days == 3 and found.date_known

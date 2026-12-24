"""Tests for job_radar.history.sent: one list of the applications you sent, from confirmed
application rows and from vacancies marked applied, with the two records of one
application joined (docs/analytics.md#what-an-application-is, #117).
"""

import datetime as dt

import job_radar.dedup as dedup
import job_radar.history.sent as history_sent
import job_radar.models as models

HH = models.ApplicationSource.HH


def at(text: str) -> dt.datetime:
    return dt.datetime.fromisoformat(text).replace(tzinfo=dt.UTC)


def row(session, company: str, when: str, **extra) -> models.Application:
    application = models.Application(
        company=dedup.get_or_create_company(session, company), applied_at=at(when), **extra
    )
    session.add(application)
    session.flush()
    return application


def vacancy(
    session,
    company: str,
    title: str = "Backend Engineer",
    *,
    marked: str | None = None,
    logged: str | None = None,
    state: models.OpportunityState = models.OpportunityState.APPLIED,
    created: str = "2026-11-01T10:00:00",
) -> models.Opportunity:
    """A vacancy; ``marked`` sets when its state changed, ``logged`` adds the decision."""
    opportunity = models.Opportunity(
        title=title,
        company=dedup.get_or_create_company(session, company),
        state=state,
        created_at=at(created),
        state_changed_at=at(marked) if marked else None,
    )
    session.add(opportunity)
    session.flush()
    if logged:
        session.add(
            models.UserAction(
                opportunity_id=opportunity.id,
                from_state=models.OpportunityState.NEW,
                to_state=models.OpportunityState.APPLIED,
                created_at=at(logged),
            )
        )
        session.flush()
    return opportunity


def test_nothing_sent(session):
    assert history_sent.sent(session) == []


def test_a_confirmed_row_alone(session):
    application = row(session, "Acme", "2026-12-01T10:00:00", role="Backend Engineer")
    row(session, "Acme", "2026-12-02T10:00:00", review=models.ApplicationReview.SUGGESTED)
    row(session, "Acme", "2026-12-03T10:00:00", review=models.ApplicationReview.DISMISSED)
    (one,) = history_sent.sent(session)
    assert one.application is application and one.opportunity is None
    assert (one.at, one.known_from, one.date_known) == (
        at("2026-12-01T10:00:00"),
        history_sent.MAIL,
        True,
    )
    assert one.role == "Backend Engineer" and one.company.name == "Acme"


def test_a_vacancy_marked_applied_alone(session):
    marked = vacancy(session, "Acme", "Python Developer", marked="2026-12-01T10:00:00")
    vacancy(session, "Acme", "Other", state=models.OpportunityState.INTERESTED)
    (one,) = history_sent.sent(session)
    assert one.opportunity is marked and one.application is None
    assert (one.at, one.known_from, one.date_known) == (
        at("2026-12-01T10:00:00"),
        history_sent.QUEUE,
        True,
    )
    assert one.role == "Python Developer" and one.opportunity_id == marked.id


def test_the_mark_is_dated_by_the_logged_decision_first(session):
    vacancy(session, "Acme", marked="2026-12-05T10:00:00", logged="2026-12-01T09:00:00")
    # an undone decision does not date it
    undone = vacancy(session, "Globex", marked="2026-12-05T10:00:00", logged="2026-12-01T09:00:00")
    action = session.query(models.UserAction).filter_by(opportunity_id=undone.id).one()
    action.undone_at = at("2026-12-01T09:01:00")
    session.flush()
    by_company = {one.company.name: one.at for one in history_sent.sent(session)}
    assert by_company == {
        "Acme": at("2026-12-01T09:00:00"),
        "Globex": at("2026-12-05T10:00:00"),
    }


def test_a_vacancy_that_became_applied_on_its_own_is_not_dated_by_an_older_decision(session):
    """You marked it interested; weeks later an hh.ru notice made it applied."""
    interested = vacancy(session, "Acme", marked="2026-11-05T10:00:00")
    session.add(
        models.UserAction(
            opportunity_id=interested.id,
            from_state=models.OpportunityState.NEW,
            to_state=models.OpportunityState.INTERESTED,
            created_at=at("2026-11-05T10:00:00"),
        )
    )
    row(session, "Acme", "2026-12-20T10:00:00", source=HH, opportunity_id=interested.id)
    (one,) = history_sent.sent(session)
    assert (one.at, one.date_known) == (at("2026-12-20T10:00:00"), False)


def test_a_row_linked_to_the_marked_vacancy_is_the_same_application(session):
    marked = vacancy(session, "Acme", marked="2026-12-20T10:00:00")
    application = row(session, "Acme", "2026-12-01T10:00:00", opportunity_id=marked.id)
    (one,) = history_sent.sent(session)
    assert one.application is application and one.opportunity is marked
    # the confirmation says when it was sent, however late the mark
    assert (one.at, one.known_from) == (at("2026-12-01T10:00:00"), history_sent.BOTH)


def test_an_unlinked_row_joins_a_mark_of_the_company_within_a_week(session):
    marked = vacancy(session, "Acme", marked="2026-12-03T10:00:00")
    application = row(session, "Acme", "2026-12-01T10:00:00")
    (one,) = history_sent.sent(session)
    assert one.application is application and one.opportunity is marked
    assert one.known_from == history_sent.BOTH


def test_too_far_apart_they_are_two_applications(session):
    vacancy(session, "Acme", marked="2026-12-10T10:00:00")
    row(session, "Acme", "2026-12-01T10:00:00")
    found = history_sent.sent(session)
    assert [one.known_from for one in found] == [history_sent.MAIL, history_sent.QUEUE]


def test_another_company_never_joins(session):
    vacancy(session, "Acme", marked="2026-12-01T10:00:00")
    row(session, "Globex", "2026-12-01T10:00:00")
    assert len(history_sent.sent(session)) == 2


def test_two_applications_to_one_company_join_by_title_then_by_date(session):
    backend = vacancy(session, "Acme", "Backend Engineer", marked="2026-12-01T10:00:00")
    data = vacancy(session, "Acme", "Data Engineer", marked="2026-12-02T10:00:00")
    # nearer to the backend mark, but it names the data role
    named = row(session, "Acme", "2026-12-01T11:00:00", role="Data  engineer")
    unnamed = row(session, "Acme", "2026-12-01T12:00:00")
    found = {one.application.id: one.opportunity for one in history_sent.sent(session)}
    assert found == {named.id: data, unnamed.id: backend}


def test_a_mark_joins_one_row_only(session):
    vacancy(session, "Acme", marked="2026-12-01T10:00:00")
    row(session, "Acme", "2026-12-01T10:00:00")
    row(session, "Acme", "2026-12-02T10:00:00")
    found = history_sent.sent(session)
    assert [one.known_from for one in found] == [history_sent.BOTH, history_sent.MAIL]


def test_a_row_linked_to_another_vacancy_is_not_joined_by_date(session):
    other = vacancy(session, "Acme", "Other", state=models.OpportunityState.INTERESTED)
    vacancy(session, "Acme", marked="2026-12-01T10:00:00")
    row(session, "Acme", "2026-12-01T10:00:00", opportunity_id=other.id)
    found = history_sent.sent(session)
    assert sorted(one.known_from for one in found) == [history_sent.MAIL, history_sent.QUEUE]
    linked = next(one for one in found if one.application)
    assert linked.opportunity is None and linked.opportunity_id == other.id


def test_an_hh_notice_takes_the_date_of_the_mark(session):
    """hh.ru sends nothing when you apply; the notice comes weeks later (docs/hh.md)."""
    marked = vacancy(session, "Acme", marked="2026-11-10T10:00:00")
    row(session, "Acme", "2026-12-20T10:00:00", source=HH)
    (one,) = history_sent.sent(session)
    assert one.opportunity is marked and one.known_from == history_sent.BOTH
    assert (one.at, one.date_known) == (at("2026-11-10T10:00:00"), True)


def test_an_hh_notice_alone_has_no_known_date(session):
    row(session, "Acme", "2026-12-20T10:00:00", source=HH)
    # a mark made after the notice is another application
    vacancy(session, "Acme", marked="2026-12-25T10:00:00")
    # and one made long before it too
    vacancy(session, "Acme", "Old", marked="2026-08-01T10:00:00")
    found = history_sent.sent(session)
    assert [(one.known_from, one.date_known) for one in found] == [
        (history_sent.QUEUE, True),
        (history_sent.MAIL, False),
        (history_sent.QUEUE, True),
    ]


def test_a_vacancy_created_already_applied_has_no_date_of_its_own(session):
    """An hh.ru notice about an unknown vacancy creates it in the Applied state."""
    created = vacancy(session, "Acme", created="2026-12-20T10:00:00")
    row(session, "Acme", "2026-12-20T10:00:00", source=HH, opportunity_id=created.id)
    (one,) = history_sent.sent(session)
    assert one.known_from == history_sent.BOTH
    assert (one.at, one.date_known) == (at("2026-12-20T10:00:00"), False)


def test_bounds_and_order(session):
    row(session, "Acme", "2026-12-01T10:00:00")
    vacancy(session, "Globex", marked="2026-12-05T10:00:00")
    row(session, "Initech", "2026-12-09T10:00:00")
    assert [one.company.name for one in history_sent.sent(session)] == [
        "Acme",
        "Globex",
        "Initech",
    ]
    inside = history_sent.sent(session, at("2026-12-05T10:00:00"), at("2026-12-09T10:00:00"))
    assert [one.company.name for one in inside] == ["Globex"]

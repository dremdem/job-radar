"""Tests for job_radar.analytics.totals: what counts as a new vacancy, a decision, an
application, a first answer, a first interview step and a rejection of a period, and the
same numbers per day (docs/analytics.md#totals).
"""

import datetime as dt

import job_radar.analytics.periods as analytics_periods
import job_radar.analytics.totals as analytics_totals
import job_radar.dedup as dedup
import job_radar.models as models

WEEK = analytics_periods.Period(dt.date(2026, 12, 14), dt.date(2026, 12, 21))


def at(text: str) -> dt.datetime:
    return dt.datetime.fromisoformat(text).replace(tzinfo=dt.UTC)


def vacancy(session, created: str, title: str = "Python Developer") -> models.Opportunity:
    opportunity = models.Opportunity(
        title=title, company=dedup.get_or_create_company(session, "Acme"), created_at=at(created)
    )
    session.add(opportunity)
    session.flush()
    return opportunity


def test_an_empty_period_is_all_zeros(session):
    data = analytics_totals.build(session, WEEK, dt.UTC)
    assert {key: data[key] for key in analytics_totals.NUMBERS} == {
        "new": 0,
        "decisions": 0,
        "interested": 0,
        "applications": 0,
        "answers": 0,
        "interviews": 0,
        "rejections": 0,
    }
    assert set(data["by_day"]) == set(analytics_totals.NUMBERS)
    for days in data["by_day"].values():
        assert days == [[f"2026-12-{n}", 0] for n in range(14, 21)]


def test_new_vacancies_count_by_created_at_inside_the_period(session):
    vacancy(session, "2026-12-13T23:59:59")
    vacancy(session, "2026-12-14T00:00:00")
    vacancy(session, "2026-12-16T12:00:00")
    vacancy(session, "2026-12-16T18:00:00")
    vacancy(session, "2026-12-20T23:59:59")
    vacancy(session, "2026-12-21T00:00:00")
    data = analytics_totals.build(session, WEEK, dt.UTC)
    assert data["new"] == 4
    assert dict(data["by_day"]["new"]) == {
        "2026-12-14": 1,
        "2026-12-15": 0,
        "2026-12-16": 2,
        "2026-12-17": 0,
        "2026-12-18": 0,
        "2026-12-19": 0,
        "2026-12-20": 1,
    }


def test_days_follow_the_local_zone(session):
    # 20:00 UTC on Sunday the 13th is Monday the 14th in Bangkok.
    vacancy(session, "2026-12-13T20:00:00")
    bangkok = dt.timezone(dt.timedelta(hours=7))
    assert analytics_totals.build(session, WEEK, dt.UTC)["new"] == 0
    data = analytics_totals.build(session, WEEK, bangkok)
    assert data["new"] == 1
    assert data["by_day"]["new"][0] == ["2026-12-14", 1]


def test_auto_ignored_vacancies_are_new_vacancies_too(session):
    vacancy(session, "2026-12-15T10:00:00").state = models.OpportunityState.AUTO_IGNORE
    assert analytics_totals.build(session, WEEK, dt.UTC)["new"] == 1


def test_decisions_skip_the_undone_ones(session):
    opportunity = vacancy(session, "2026-12-01T10:00:00")

    def decision(created: str, undone: str | None = None) -> models.UserAction:
        return models.UserAction(
            opportunity_id=opportunity.id,
            from_state=models.OpportunityState.NEW,
            to_state=models.OpportunityState.IGNORE,
            created_at=at(created),
            undone_at=at(undone) if undone else None,
        )

    session.add_all(
        [
            decision("2026-12-15T10:00:00"),
            decision("2026-12-16T10:00:00"),
            decision("2026-12-17T10:00:00", undone="2026-12-17T10:01:00"),
            decision("2026-12-22T10:00:00"),
        ]
    )
    assert analytics_totals.build(session, WEEK, dt.UTC)["decisions"] == 2


def test_applications_count_only_the_confirmed_ones(session):
    company = dedup.get_or_create_company(session, "Acme")
    for review, applied in [
        (models.ApplicationReview.CONFIRMED, "2026-12-15T09:00:00"),
        (models.ApplicationReview.SUGGESTED, "2026-12-15T09:00:00"),
        (models.ApplicationReview.DISMISSED, "2026-12-15T09:00:00"),
        (models.ApplicationReview.CONFIRMED, "2026-12-02T09:00:00"),
    ]:
        session.add(models.Application(company=company, applied_at=at(applied), review=review))
    assert analytics_totals.build(session, WEEK, dt.UTC)["applications"] == 1


def test_rejections_count_by_rejected_at(session):
    company = dedup.get_or_create_company(session, "Acme")
    for rejected in ("2026-12-14T08:00:00", "2026-12-19T08:00:00", "2026-12-21T08:00:00"):
        session.add(
            models.Rejection(
                company=company, source=models.RejectionSource.MANUAL, rejected_at=at(rejected)
            )
        )
    assert analytics_totals.build(session, WEEK, dt.UTC)["rejections"] == 2


def test_interested_counts_the_decisions_that_marked_a_vacancy_interested(session):
    opportunity = vacancy(session, "2026-12-01T10:00:00")

    def decision(to: models.OpportunityState, created: str, undone: bool = False) -> None:
        session.add(
            models.UserAction(
                opportunity_id=opportunity.id,
                from_state=models.OpportunityState.NEW,
                to_state=to,
                created_at=at(created),
                undone_at=at(created) if undone else None,
            )
        )

    decision(models.OpportunityState.INTERESTED, "2026-12-15T10:00:00")
    decision(models.OpportunityState.INTERESTED, "2026-12-16T10:00:00", undone=True)
    decision(models.OpportunityState.IGNORE, "2026-12-16T11:00:00")
    decision(models.OpportunityState.INTERESTED, "2026-12-21T00:00:00")
    session.commit()
    data = analytics_totals.build(session, WEEK, dt.UTC)
    assert (data["decisions"], data["interested"]) == (2, 1)


def application(session, company: str, when: str, **extra) -> None:
    session.add(
        models.Application(
            company=dedup.get_or_create_company(session, company), applied_at=at(when), **extra
        )
    )


def event(session, company: str, kind: str, when: str) -> None:
    session.add(
        models.CompanyEvent(
            company_id=dedup.get_or_create_company(session, company).id, kind=kind, at=at(when)
        )
    )


def test_first_answers_and_interview_steps_are_dated_by_the_answer(session):
    # applied weeks ago, the first answer and the first interview step come this week
    application(session, "Acme", "2026-11-20T10:00:00")
    event(session, "Acme", "recruiter_outreach", "2026-12-14T09:00:00")
    event(session, "Acme", "interview", "2026-12-18T09:00:00")
    # a second interview step of the same application is not a first one
    event(session, "Acme", "test_task", "2026-12-19T09:00:00")
    # answered last week, the interview is this week: one interview step, no first answer
    application(session, "Globex", "2026-12-01T10:00:00")
    event(session, "Globex", "recruiter_outreach", "2026-12-10T09:00:00")
    event(session, "Globex", "call", "2026-12-15T09:00:00")
    # applied and rejected this week
    application(session, "Initech", "2026-12-15T10:00:00")
    session.add(
        models.Rejection(
            company=dedup.get_or_create_company(session, "Initech"),
            source=models.RejectionSource.MANUAL,
            rejected_at=at("2026-12-17T10:00:00"),
        )
    )
    # the first answer comes after the week
    application(session, "Hooli", "2026-12-16T10:00:00")
    event(session, "Hooli", "interview", "2026-12-22T09:00:00")
    # an event of a company with no application answers nothing
    event(session, "Umbrella", "interview", "2026-12-16T09:00:00")
    # a suggested application is not an application yet
    application(session, "Wonka", "2026-12-14T10:00:00", review=models.ApplicationReview.SUGGESTED)
    event(session, "Wonka", "interview", "2026-12-16T09:00:00")
    session.commit()
    data = analytics_totals.build(session, WEEK, dt.UTC)
    assert (data["answers"], data["interviews"], data["rejections"]) == (2, 2, 1)


def test_log_start_is_the_local_day_of_the_first_decision(session):
    assert analytics_totals.log_start(session, dt.UTC) is None
    opportunity = vacancy(session, "2026-11-01T10:00:00")
    for created in ("2026-11-19T20:00:00", "2026-12-01T10:00:00"):
        session.add(
            models.UserAction(
                opportunity_id=opportunity.id,
                from_state=models.OpportunityState.NEW,
                to_state=models.OpportunityState.IGNORE,
                created_at=at(created),
            )
        )
    session.commit()
    assert analytics_totals.log_start(session, dt.UTC) == dt.date(2026, 11, 19)
    bangkok = dt.timezone(dt.timedelta(hours=7))
    assert analytics_totals.log_start(session, bangkok) == dt.date(2026, 11, 20)


def test_applications_count_the_vacancies_marked_applied_too(session):
    """One application known from both records is one; a mark alone is one (#117)."""
    for company, changed in (("Acme", "2026-12-15T10:00:00"), ("Globex", "2026-12-16T10:00:00")):
        session.add(
            models.Opportunity(
                title="Backend Engineer",
                company=dedup.get_or_create_company(session, company),
                state=models.OpportunityState.APPLIED,
                created_at=at("2026-12-01T10:00:00"),
                state_changed_at=at(changed),
            )
        )
    application(session, "Acme", "2026-12-15T09:00:00")
    application(session, "Initech", "2026-12-17T09:00:00")
    # marked before the week
    session.add(
        models.Opportunity(
            title="Backend Engineer",
            company=dedup.get_or_create_company(session, "Hooli"),
            state=models.OpportunityState.APPLIED,
            created_at=at("2026-12-01T10:00:00"),
            state_changed_at=at("2026-12-10T10:00:00"),
        )
    )
    session.commit()
    assert analytics_totals.build(session, WEEK, dt.UTC)["applications"] == 3


def test_every_number_is_counted_by_day_and_the_days_add_up(session):
    opportunity = vacancy(session, "2026-12-14T10:00:00")
    for to, created in (
        (models.OpportunityState.INTERESTED, "2026-12-15T10:00:00"),
        (models.OpportunityState.IGNORE, "2026-12-15T11:00:00"),
        (models.OpportunityState.IGNORE, "2026-12-18T11:00:00"),
    ):
        session.add(
            models.UserAction(
                opportunity_id=opportunity.id,
                from_state=models.OpportunityState.NEW,
                to_state=to,
                created_at=at(created),
            )
        )
    application(session, "Initech", "2026-12-15T10:00:00")
    application(session, "Hooli", "2026-12-16T10:00:00")
    event(session, "Initech", "recruiter_outreach", "2026-12-16T09:00:00")
    event(session, "Initech", "interview", "2026-12-19T09:00:00")
    session.add(
        models.Rejection(
            company=dedup.get_or_create_company(session, "Hooli"),
            source=models.RejectionSource.MANUAL,
            rejected_at=at("2026-12-20T10:00:00"),
        )
    )
    session.commit()
    data = analytics_totals.build(session, WEEK, dt.UTC)

    def days(key: str) -> dict[str, int]:
        return {day[-2:]: count for day, count in data["by_day"][key] if count}

    assert days("new") == {"14": 1}
    assert days("decisions") == {"15": 2, "18": 1}
    assert days("interested") == {"15": 1}
    assert days("applications") == {"15": 1, "16": 1}
    assert days("answers") == {"16": 1, "20": 1}
    assert days("interviews") == {"19": 1}
    assert days("rejections") == {"20": 1}
    for key in analytics_totals.NUMBERS:
        assert sum(count for _, count in data["by_day"][key]) == data[key]

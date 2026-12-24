"""Tests for job_radar.analytics.totals: what counts as a new vacancy, a decision, an
application and a rejection of a period, and the count per day (docs/analytics.md#totals).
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
        "applications": 0,
        "rejections": 0,
    }
    assert data["new_by_day"] == [[f"2026-12-{n}", 0] for n in range(14, 21)]


def test_new_vacancies_count_by_created_at_inside_the_period(session):
    vacancy(session, "2026-12-13T23:59:59")
    vacancy(session, "2026-12-14T00:00:00")
    vacancy(session, "2026-12-16T12:00:00")
    vacancy(session, "2026-12-16T18:00:00")
    vacancy(session, "2026-12-20T23:59:59")
    vacancy(session, "2026-12-21T00:00:00")
    data = analytics_totals.build(session, WEEK, dt.UTC)
    assert data["new"] == 4
    assert dict(data["new_by_day"]) == {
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
    assert data["new_by_day"][0] == ["2026-12-14", 1]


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

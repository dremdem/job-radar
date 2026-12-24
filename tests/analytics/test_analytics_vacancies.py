"""Tests for job_radar.analytics.vacancies: the vacancies that arrived in a period counted
by how far they went, and the list behind each number
(docs/analytics.md#vacancies-of-the-period).
"""

import datetime as dt

import sqlalchemy as sa

import job_radar.analytics.periods as analytics_periods
import job_radar.analytics.reports as analytics_reports
import job_radar.analytics.vacancies as analytics_vacancies
import job_radar.dedup as dedup
import job_radar.models as models

WEEK = analytics_periods.Period(dt.date(2026, 12, 7), dt.date(2026, 12, 14))
STATE = models.OpportunityState


def vacancy(session, title: str, state: models.OpportunityState, created: str) -> None:
    session.add(
        models.Opportunity(
            title=title,
            company=dedup.get_or_create_company(session, "Acme"),
            state=state,
            created_at=dt.datetime.fromisoformat(created).replace(tzinfo=dt.UTC),
        )
    )


def every_stage(session) -> None:
    """Ten vacancies of the week in every state, and two that arrived outside it."""
    for n in range(4):
        vacancy(session, f"Auto {n}", STATE.AUTO_IGNORE, "2026-12-07T08:00:00")
    vacancy(session, "New 0", STATE.NEW, "2026-12-08T08:00:00")
    vacancy(session, "New 1", STATE.NEW, "2026-12-08T09:00:00")
    vacancy(session, "Ignored", STATE.IGNORE, "2026-12-09T08:00:00")
    vacancy(session, "Interested 0", STATE.INTERESTED, "2026-12-10T08:00:00")
    vacancy(session, "Interested 1", STATE.INTERESTED, "2026-12-11T08:00:00")
    vacancy(session, "Applied", STATE.APPLIED, "2026-12-13T23:59:00")
    vacancy(session, "Earlier", STATE.APPLIED, "2026-12-06T23:59:00")
    vacancy(session, "Later", STATE.NEW, "2026-12-14T00:00:00")
    session.commit()


def test_an_empty_period(session):
    data = analytics_vacancies.build(session, WEEK, dt.UTC)
    assert data == dict.fromkeys(analytics_vacancies.GROUPS, 0)


def test_every_stage_is_a_part_of_the_one_before(session):
    every_stage(session)
    data = analytics_vacancies.build(session, WEEK, dt.UTC)
    assert [data[key] for key in analytics_vacancies.STAGES] == [10, 6, 4, 3, 1]


def test_the_groups_outside_the_funnel(session):
    every_stage(session)
    data = analytics_vacancies.build(session, WEEK, dt.UTC)
    assert (data["auto_ignored"], data["to_review"], data["ignored"]) == (4, 2, 1)
    # nothing is lost between the stages
    assert data["arrived"] == data["auto_ignored"] + data["passed"]
    assert data["passed"] == data["to_review"] + data["reviewed"]
    assert data["reviewed"] == data["ignored"] + data["interested"]


def test_the_list_behind_a_number_is_newest_first(session):
    every_stage(session)
    titles = [o.title for o in analytics_vacancies.listing(session, WEEK, "interested", dt.UTC)]
    assert titles == ["Applied", "Interested 1", "Interested 0"]
    for key in analytics_vacancies.GROUPS:
        found = analytics_vacancies.listing(session, WEEK, key, dt.UTC)
        assert len(found) == analytics_vacancies.build(session, WEEK, dt.UTC)[key]


def test_the_period_is_in_the_local_zone(session):
    every_stage(session)
    bangkok = dt.timezone(dt.timedelta(hours=7))
    # 23:59 UTC on Sunday is Monday morning in Bangkok: the applied one leaves the week,
    # and the one of Saturday 23:59 UTC comes in
    data = analytics_vacancies.build(session, WEEK, bangkok)
    assert data["arrived"] == 10 and data["applied"] == 1
    titles = [o.title for o in analytics_vacancies.listing(session, WEEK, "applied", bangkok)]
    assert titles == ["Earlier"]


def test_the_section_is_live_and_never_stored(session):
    vacancy(session, "Python Developer", STATE.NEW, "2026-12-08T10:00:00")
    session.commit()
    now = dt.datetime(2026, 12, 24, tzinfo=dt.UTC)
    assert "vacancies" not in analytics_reports.build(session, WEEK, tz=dt.UTC)
    session.scalars(sa.select(models.Opportunity)).one().state = STATE.APPLIED
    session.commit()
    report = analytics_reports.load(session, WEEK, now=now, tz=dt.UTC)
    assert report.stored and report.data["vacancies"]["applied"] == 1

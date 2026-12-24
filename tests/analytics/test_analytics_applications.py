"""Tests for job_radar.analytics.applications: the applications of a period with every
outcome (answered, interview, rejected, silent, waiting too long), the time to the first
answer and the rows of the table (docs/analytics.md#applications-of-the-period).
"""

import datetime as dt

import job_radar.analytics.applications as analytics_applications
import job_radar.analytics.periods as analytics_periods
import job_radar.analytics.reports as analytics_reports
import job_radar.dedup as dedup
import job_radar.models as models

WEEK = analytics_periods.Period(dt.date(2026, 12, 7), dt.date(2026, 12, 14))
NOW = dt.datetime(2026, 12, 24, 5, tzinfo=dt.UTC)


def at(text: str) -> dt.datetime:
    return dt.datetime.fromisoformat(text).replace(tzinfo=dt.UTC)


def applied(session, company: str, when: str, **extra) -> models.Application:
    application = models.Application(
        company=dedup.get_or_create_company(session, company), applied_at=at(when), **extra
    )
    session.add(application)
    session.flush()
    return application


def rejected(session, company: str, when: str) -> None:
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


def every_stage(session) -> None:
    """Six applications sent in the week, one of each fate, and two outside it."""
    # rejected the same day
    applied(session, "Rejected Co", "2026-12-07T09:00:00", role="Backend Engineer")
    rejected(session, "Rejected Co", "2026-12-07T15:00:00")
    # a reply after 2 days, an interview after 5, a rejection after 20
    applied(session, "Interview Co", "2026-12-08T09:00:00")
    event(session, "Interview Co", "recruiter_outreach", "2026-12-10T09:00:00")
    event(session, "Interview Co", "interview", "2026-12-13T09:00:00")
    rejected(session, "Interview Co", "2026-12-28T09:00:00")
    # a call after 9 days
    applied(session, "Call Co", "2026-12-09T09:00:00")
    event(session, "Call Co", "call", "2026-12-18T10:00:00")
    # silent for 16 days: waiting too long
    applied(session, "Silent Co", "2026-12-07T12:00:00")
    # silent for 10 days and 20 hours: not over the limit yet
    applied(session, "Fresh Co", "2026-12-13T09:00:00")
    # hh.ru: rejected, but the application date is unknown
    applied(session, "Hh Co", "2026-12-11T09:00:00", source=models.ApplicationSource.HH)
    rejected(session, "Hh Co", "2026-12-11T09:00:00")
    # not this week, and not confirmed
    applied(session, "Earlier Co", "2026-12-06T23:00:00")
    applied(session, "Maybe Co", "2026-12-08T09:00:00", review=models.ApplicationReview.SUGGESTED)
    session.commit()


def test_an_empty_period(session):
    data = analytics_applications.build(session, WEEK, dt.UTC, NOW)
    assert data["sent"] == data["answered"] == data["silent"] == data["waiting"] == 0
    assert data["median_days"] is None and data["timed"] == 0
    assert data["rows"] == []
    assert [label for label, _ in data["histogram"]] == [
        "same day",
        "1-3",
        "4-7",
        "8-14",
        "15-30",
        "over 30",
    ]


def test_every_stage_is_counted(session):
    every_stage(session)
    data = analytics_applications.build(session, WEEK, dt.UTC, NOW)
    assert data["sent"] == 6
    assert data["answered"] == 4
    assert data["interview"] == 2
    # the interview that ended in a rejection counts in both
    assert data["rejected"] == 3
    assert data["silent"] == 2
    assert data["waiting"] == 1


def test_time_to_the_first_answer(session):
    every_stage(session)
    data = analytics_applications.build(session, WEEK, dt.UTC, NOW)
    # 0 (rejected), 2 (the reply, not the later interview), 9 (the call); hh.ru is left out
    assert data["timed"] == 3
    assert data["median_days"] == 2
    assert dict(data["histogram"]) == {
        "same day": 1,
        "1-3": 1,
        "4-7": 0,
        "8-14": 1,
        "15-30": 0,
        "over 30": 0,
    }


def test_rows_are_newest_first_with_their_outcome(session):
    every_stage(session)
    rows = analytics_applications.build(session, WEEK, dt.UTC, NOW)["rows"]
    assert [row["company"] for row in rows] == [
        "Fresh Co",
        "Hh Co",
        "Call Co",
        "Interview Co",
        "Silent Co",
        "Rejected Co",
    ]
    by_company = {row["company"]: row for row in rows}
    interview = by_company["Interview Co"]
    assert (interview["applied"], interview["first_kind"], interview["first_at"]) == (
        "2026-12-08",
        "reply",
        "2026-12-10",
    )
    assert interview["days"] == 2 and interview["interview"] and interview["rejected"]
    assert interview["waiting_days"] is None
    assert by_company["Silent Co"]["waiting_days"] == 16
    assert by_company["Silent Co"]["first_kind"] is None
    assert by_company["Fresh Co"]["waiting_days"] == 10
    assert by_company["Hh Co"]["days"] is None and not by_company["Hh Co"]["date_known"]
    assert by_company["Rejected Co"]["role"] == "Backend Engineer"


def test_an_answer_after_the_period_still_counts_for_its_application(session):
    """The section is about the applications sent in the period, whenever the answer came."""
    applied(session, "Acme", "2026-12-12T09:00:00")
    rejected(session, "Acme", "2026-12-22T09:00:00")
    session.commit()
    data = analytics_applications.build(session, WEEK, dt.UTC, NOW)
    assert (data["sent"], data["rejected"], data["median_days"]) == (1, 1, 10)


def test_a_vacancy_marked_applied_is_an_application(session):
    """Without a confirmation the mark in the queue is the application (#117)."""
    opportunity = models.Opportunity(
        title="Backend Engineer",
        company=dedup.get_or_create_company(session, "Acme"),
        state=models.OpportunityState.APPLIED,
        created_at=at("2026-12-07T10:00:00"),
        state_changed_at=at("2026-12-08T10:00:00"),
    )
    session.add(opportunity)
    # the same application once more: its confirmation, not linked to the vacancy
    applied(session, "Acme", "2026-12-08T09:00:00")
    # marked only, another company, answered
    session.add(
        models.Opportunity(
            title="Python Developer",
            company=dedup.get_or_create_company(session, "Globex"),
            state=models.OpportunityState.APPLIED,
            created_at=at("2026-12-07T10:00:00"),
            state_changed_at=at("2026-12-09T10:00:00"),
        )
    )
    rejected(session, "Globex", "2026-12-11T12:00:00")
    session.commit()
    data = analytics_applications.build(session, WEEK, dt.UTC, NOW)
    assert (data["sent"], data["answered"], data["rejected"]) == (2, 1, 1)
    by_company = {row["company"]: row for row in data["rows"]}
    assert by_company["Acme"]["known_from"] == "both"
    assert by_company["Acme"]["opportunity_id"] == opportunity.id
    assert by_company["Globex"]["known_from"] == "queue"
    assert (by_company["Globex"]["role"], by_company["Globex"]["days"]) == ("Python Developer", 2)


def test_the_section_is_live_and_never_stored(session):
    session.add(
        models.Opportunity(
            title="Python Developer",
            company=dedup.get_or_create_company(session, "Acme"),
            created_at=at("2026-12-08T10:00:00"),
        )
    )
    applied(session, "Acme", "2026-12-08T12:00:00")
    session.commit()
    section = next(s for s in analytics_reports.SECTIONS if s.key == "applications")
    assert section.live
    assert analytics_reports.build(session, WEEK, tz=dt.UTC) == ["totals"]
    # the answer comes after the report was stored: the live section sees it
    rejected(session, "Acme", "2026-12-20T09:00:00")
    session.commit()
    report = analytics_reports.load(session, WEEK, now=NOW, tz=dt.UTC)
    assert report.stored
    assert report.data["applications"]["rejected"] == 1
    assert report.data["totals"]["rejections"] == 0

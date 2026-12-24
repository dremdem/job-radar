"""Tests for job_radar.analytics.dynamics: the numbers of Totals for the chosen period and
the periods before it, taken from the stored reports where they exist, and the chosen
period by day (docs/analytics.md#dynamics).
"""

import datetime as dt

import sqlalchemy as sa

import job_radar.analytics.dynamics as analytics_dynamics
import job_radar.analytics.periods as analytics_periods
import job_radar.analytics.reports as analytics_reports
import job_radar.analytics.totals as analytics_totals
import job_radar.dedup as dedup
import job_radar.models as models

# A Thursday; the week of 21-27 December is the current one.
NOW = dt.datetime(2026, 12, 24, 5, tzinfo=dt.UTC)
THIS_WEEK = analytics_periods.Period(dt.date(2026, 12, 21), dt.date(2026, 12, 28))
LAST_WEEK = analytics_periods.Period(dt.date(2026, 12, 14), dt.date(2026, 12, 21))


def at(text: str) -> dt.datetime:
    return dt.datetime.fromisoformat(text).replace(tzinfo=dt.UTC)


def vacancy(session, created: str) -> models.Opportunity:
    opportunity = models.Opportunity(
        title="Python Developer",
        company=dedup.get_or_create_company(session, "Acme"),
        created_at=at(created),
    )
    session.add(opportunity)
    session.commit()
    return opportunity


def decision(session, opportunity: models.Opportunity, created: str) -> None:
    session.add(
        models.UserAction(
            opportunity_id=opportunity.id,
            from_state=models.OpportunityState.NEW,
            to_state=models.OpportunityState.IGNORE,
            created_at=at(created),
        )
    )
    session.commit()


def build(session, period=THIS_WEEK) -> dict:
    return analytics_dynamics.build(session, period, dt.UTC, now=NOW)


def test_an_empty_database_has_only_the_chosen_period(session):
    data = build(session)
    (row,) = data["periods"]
    assert row == {
        "start": "2026-12-21",
        "label": THIS_WEEK.label,
        "stored": False,
        "finished": False,
        "new": 0,
        "decisions": 0,
        "applications": 0,
        "answers": 0,
        "rejections": 0,
    }
    assert set(data["by_day"]) == set(analytics_dynamics.SERIES)
    assert data["by_day"]["new"] == [[f"2026-12-{n}", 0] for n in range(21, 28)]


def test_periods_go_back_to_the_first_vacancy_and_end_with_the_chosen_one(session):
    vacancy(session, "2026-12-08T10:00:00")
    vacancy(session, "2026-12-15T10:00:00")
    vacancy(session, "2026-12-16T10:00:00")
    vacancy(session, "2026-12-22T10:00:00")
    data = build(session)
    assert [(row["start"], row["new"]) for row in data["periods"]] == [
        ("2026-12-07", 1),
        ("2026-12-14", 2),
        ("2026-12-21", 1),
    ]
    assert [row["finished"] for row in data["periods"]] == [True, True, False]
    # a past period is chosen: nothing after it is shown
    past = build(session, LAST_WEEK)
    assert [row["start"] for row in past["periods"]] == ["2026-12-07", "2026-12-14"]
    assert dict(past["by_day"]["new"])["2026-12-15"] == 1


def test_at_most_twelve_periods(session):
    vacancy(session, "2026-01-05T10:00:00")
    rows = build(session)["periods"]
    assert len(rows) == analytics_dynamics.PERIODS == 12
    assert rows[0]["start"] == "2026-10-05" and rows[-1]["start"] == "2026-12-21"


def test_the_periods_follow_the_length_of_the_chosen_one(session):
    vacancy(session, "2026-10-20T10:00:00")
    december = analytics_periods.containing("month", dt.date(2026, 12, 24))
    data = build(session, december)
    assert [row["label"] for row in data["periods"]] == ["Oct 2026", "Nov 2026", "Dec 2026"]
    assert len(data["by_day"]["new"]) == 31


def test_a_finished_period_takes_its_stored_totals(session):
    vacancy(session, "2026-12-15T10:00:00")
    analytics_reports.build(session, LAST_WEEK, tz=dt.UTC)
    # arrives after the report was stored: the stored period stays as it was
    vacancy(session, "2026-12-16T10:00:00")
    vacancy(session, "2026-12-22T10:00:00")
    last, this = build(session)["periods"]
    assert (last["new"], last["stored"]) == (1, True)
    assert (this["new"], this["stored"]) == (1, False)
    # the chosen period itself is the stored one, and so are its days
    past = build(session, LAST_WEEK)
    assert past["periods"][-1]["new"] == 1
    assert sum(count for _, count in past["by_day"]["new"]) == 1


def test_a_row_stored_by_an_older_totals_is_counted_now(session):
    vacancy(session, "2026-12-15T10:00:00")
    analytics_reports.build(session, LAST_WEEK, tz=dt.UTC)
    row = session.scalar(sa.select(models.AnalyticsReport))
    row.data = {"new": 99, analytics_reports.VERSION_KEY: analytics_totals.VERSION - 1}
    session.commit()
    last = build(session)["periods"][0]
    assert (last["new"], last["stored"]) == (1, False)


def test_decisions_before_the_action_log_are_not_recorded(session):
    old = vacancy(session, "2026-12-01T10:00:00")
    vacancy(session, "2026-12-22T10:00:00")
    # the log starts on Wednesday of the second week
    decision(session, old, "2026-12-09T10:00:00")
    decision(session, old, "2026-12-15T10:00:00")
    rows = build(session)["periods"]
    assert [row["decisions"] for row in rows] == [None, 1, 1, 0]


def test_an_empty_action_log_leaves_the_decisions_at_zero(session):
    vacancy(session, "2026-12-15T10:00:00")
    assert [row["decisions"] for row in build(session)["periods"]] == [0, 0]

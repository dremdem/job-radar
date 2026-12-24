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
        "end": "2026-12-28",
        "label": THIS_WEEK.label,
        "stored": False,
        "finished": False,
        "queue": 0,
        "queue_day": "2026-12-24",
        "new": 0,
        "decisions": 0,
        "applications": 0,
        "answers": 0,
        "rejections": 0,
    }
    assert set(data["by_day"]) == {*analytics_dynamics.SERIES, analytics_dynamics.QUEUE}
    assert (data["today"], data["queue_since"]) == ("2026-12-24", None)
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


def snapshots(session) -> list[models.QueueSnapshot]:
    return list(session.scalars(sa.select(models.QueueSnapshot).order_by(models.QueueSnapshot.day)))


def test_record_writes_the_states_of_today_once_a_day(session):
    vacancy(session, "2026-12-22T10:00:00")
    vacancy(session, "2026-12-22T11:00:00").state = models.OpportunityState.AUTO_IGNORE
    session.commit()
    analytics_dynamics.record(session, now=NOW, tz=dt.UTC)
    (row,) = snapshots(session)
    assert row.day == dt.date(2026, 12, 24)
    assert row.counts == {"new": 1, "interested": 0, "ignore": 0, "applied": 0, "auto_ignore": 1}
    # later on the same day: the numbers of the day are replaced
    vacancy(session, "2026-12-24T06:00:00")
    analytics_dynamics.record(session, now=NOW + dt.timedelta(hours=3), tz=dt.UTC)
    (row,) = snapshots(session)
    assert row.counts["new"] == 2
    # the next day gets its own row
    analytics_dynamics.record(session, now=NOW + dt.timedelta(days=1), tz=dt.UTC)
    assert [one.day.day for one in snapshots(session)] == [24, 25]
    assert analytics_dynamics.recorded_since(session) == dt.date(2026, 12, 24)


def test_record_follows_the_local_day(session):
    vacancy(session, "2026-12-22T10:00:00")
    bangkok = dt.timezone(dt.timedelta(hours=7))
    late = dt.datetime(2026, 12, 24, 20, tzinfo=dt.UTC)
    assert analytics_dynamics.record(session, now=late, tz=bangkok).day == dt.date(2026, 12, 25)


def test_nothing_is_recorded_on_a_database_without_vacancies(session):
    assert analytics_dynamics.record(session, now=NOW, tz=dt.UTC) is None
    assert snapshots(session) == []


def snapshot(session, day: str, size: int) -> None:
    session.add(models.QueueSnapshot(day=dt.date.fromisoformat(day), counts={"new": size}))
    session.commit()


def test_the_queue_of_a_period_is_its_last_recorded_day(session):
    vacancy(session, "2026-12-01T10:00:00")
    vacancy(session, "2026-12-22T10:00:00")
    # the week of the 7th: recorded twice; the week of the 14th: recorded on Wednesday only
    snapshot(session, "2026-12-10", 7)
    snapshot(session, "2026-12-13", 9)
    snapshot(session, "2026-12-16", 4)
    # today's row is older than this moment: the current period is counted now
    snapshot(session, "2026-12-24", 99)
    rows = build(session)["periods"]
    assert [(row["queue"], row["queue_day"]) for row in rows] == [
        (None, None),
        (9, "2026-12-13"),
        (4, "2026-12-16"),
        (2, "2026-12-24"),
    ]


def test_the_queue_by_day_is_recorded_days_then_today_then_nothing(session):
    vacancy(session, "2026-12-22T10:00:00")
    snapshot(session, "2026-12-22", 5)
    data = build(session)
    assert [size for _, size in data["by_day"]["queue"]] == [None, 5, None, 1, None, None, None]
    assert data["queue_since"] == "2026-12-22"
    # a past period has no today in it
    snapshot(session, "2026-12-16", 3)
    past = build(session, LAST_WEEK)
    assert [size for _, size in past["by_day"]["queue"]] == [None, None, 3, None, None, None, None]
    assert past["periods"][-1]["queue"] == 3

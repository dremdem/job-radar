"""Tests for job_radar.analytics.reports: a finished period is stored once and stays as
it was, the missing reports are found from the first vacancy on, and the page gets the
stored report or a live count (docs/analytics.md#reports).
"""

import datetime as dt

import sqlalchemy as sa

import job_radar.analytics.periods as analytics_periods
import job_radar.analytics.reports as analytics_reports
import job_radar.dedup as dedup
import job_radar.models as models

# A Thursday; the week of 21-27 December is the current one.
NOW = dt.datetime(2026, 12, 24, 5, tzinfo=dt.UTC)
LAST_WEEK = analytics_periods.Period(dt.date(2026, 12, 14), dt.date(2026, 12, 21))
THIS_WEEK = analytics_periods.Period(dt.date(2026, 12, 21), dt.date(2026, 12, 28))


def vacancy(session, created: dt.datetime) -> models.Opportunity:
    opportunity = models.Opportunity(
        title="Python Developer",
        company=dedup.get_or_create_company(session, "Acme"),
        created_at=created,
    )
    session.add(opportunity)
    session.commit()
    return opportunity


def stored(session) -> list[models.AnalyticsReport]:
    return list(
        session.scalars(
            sa.select(models.AnalyticsReport).order_by(models.AnalyticsReport.period_start)
        )
    )


def test_every_section_has_a_unique_key():
    keys = [section.key for section in analytics_reports.SECTIONS]
    assert len(keys) == len(set(keys))
    assert "totals" in keys


def test_build_stores_a_period_once(session):
    vacancy(session, dt.datetime(2026, 12, 15, 10, tzinfo=dt.UTC))
    assert analytics_reports.build(session, LAST_WEEK, tz=dt.UTC) == ["totals"]
    assert analytics_reports.build(session, LAST_WEEK, tz=dt.UTC) == []
    (row,) = stored(session)
    assert (row.period_start, row.period_end, row.kind) == (
        LAST_WEEK.start,
        LAST_WEEK.end,
        "totals",
    )
    assert row.data["new"] == 1


def test_a_stored_report_stays_as_it_was(session):
    vacancy(session, dt.datetime(2026, 12, 15, 10, tzinfo=dt.UTC))
    analytics_reports.build(session, LAST_WEEK, tz=dt.UTC)
    # a late arrival dated inside the stored period
    vacancy(session, dt.datetime(2026, 12, 16, 10, tzinfo=dt.UTC))
    report = analytics_reports.load(session, LAST_WEEK, now=NOW, tz=dt.UTC)
    assert report.stored
    assert report.data["totals"]["new"] == 1
    assert analytics_reports.compute(session, LAST_WEEK, dt.UTC)["totals"]["new"] == 2


def test_rebuild_replaces_the_stored_report(session):
    vacancy(session, dt.datetime(2026, 12, 15, 10, tzinfo=dt.UTC))
    analytics_reports.build(session, LAST_WEEK, tz=dt.UTC)
    vacancy(session, dt.datetime(2026, 12, 16, 10, tzinfo=dt.UTC))
    assert analytics_reports.build(session, LAST_WEEK, rebuild=True, tz=dt.UTC) == ["totals"]
    (row,) = stored(session)
    assert row.data["new"] == 2


def test_nothing_is_due_on_an_empty_database(session):
    assert analytics_reports.build_due(session, now=NOW, tz=dt.UTC) == []
    assert stored(session) == []


def test_nothing_is_due_before_the_first_period_ends(session):
    vacancy(session, dt.datetime(2026, 12, 22, 10, tzinfo=dt.UTC))
    assert analytics_reports.build_due(session, now=NOW, tz=dt.UTC) == []


def test_build_due_stores_the_last_finished_period_exactly_once(session):
    vacancy(session, dt.datetime(2026, 12, 15, 10, tzinfo=dt.UTC))
    assert analytics_reports.build_due(session, now=NOW, tz=dt.UTC) == [LAST_WEEK]
    assert analytics_reports.build_due(session, now=NOW, tz=dt.UTC) == []
    assert len(stored(session)) == 1


def test_build_due_goes_back_to_the_first_vacancy(session):
    vacancy(session, dt.datetime(2026, 12, 2, 10, tzinfo=dt.UTC))
    built = analytics_reports.build_due(session, now=NOW, tz=dt.UTC)
    assert [p.start.isoformat() for p in built] == ["2026-11-30", "2026-12-07", "2026-12-14"]
    # A week with nothing in it is still a report: zero is a number.
    assert [row.data["new"] for row in stored(session)] == [1, 0, 0]


def test_build_due_stores_at_most_the_latest_ones(session):
    vacancy(session, dt.datetime(2026, 1, 5, 10, tzinfo=dt.UTC))
    built = analytics_reports.build_due(session, now=NOW, tz=dt.UTC)
    assert len(built) == analytics_reports.BACKFILL == 23
    assert built[-1] == LAST_WEEK
    assert built[0].start == dt.date(2026, 7, 13)


def test_build_due_follows_the_period_setting(session):
    vacancy(session, dt.datetime(2026, 10, 20, 10, tzinfo=dt.UTC))
    analytics_periods.save_length(session, "month")
    built = analytics_reports.build_due(session, now=NOW, tz=dt.UTC)
    assert [p.label for p in built] == ["Oct 2026", "Nov 2026"]


def test_the_next_period_is_stored_when_it_ends(session):
    vacancy(session, dt.datetime(2026, 12, 15, 10, tzinfo=dt.UTC))
    analytics_reports.build_due(session, now=NOW, tz=dt.UTC)
    later = dt.datetime(2026, 12, 28, 0, 5, tzinfo=dt.UTC)
    assert analytics_reports.build_due(session, now=later, tz=dt.UTC) == [THIS_WEEK]


def test_load_counts_the_current_period_live(session):
    vacancy(session, dt.datetime(2026, 12, 22, 10, tzinfo=dt.UTC))
    report = analytics_reports.load(session, THIS_WEEK, now=NOW, tz=dt.UTC)
    assert not report.stored
    assert report.data["totals"]["new"] == 1
    assert stored(session) == []


def test_load_as_the_period_before_leaves_out_what_needs_no_period_before(session):
    own = {section.key for section in analytics_reports.SECTIONS if section.self_contained}
    assert own == {"calibration", "cv_variants", "titles", "technologies", "cv"}
    every = {section.key for section in analytics_reports.SECTIONS}

    report = analytics_reports.load(session, LAST_WEEK, now=NOW, tz=dt.UTC, before=True)
    assert set(report.data) == every - own
    assert set(analytics_reports.load(session, LAST_WEEK, now=NOW, tz=dt.UTC).data) == every


def test_load_counts_a_finished_period_live_when_nothing_is_stored(session):
    vacancy(session, dt.datetime(2026, 12, 15, 10, tzinfo=dt.UTC))
    report = analytics_reports.load(session, LAST_WEEK, now=NOW, tz=dt.UTC)
    assert not report.stored
    assert report.data["totals"]["new"] == 1


def test_stored_periods_lists_the_chosen_length_newest_first(session):
    vacancy(session, dt.datetime(2026, 12, 2, 10, tzinfo=dt.UTC))
    analytics_reports.build_due(session, now=NOW, tz=dt.UTC)
    analytics_reports.build(
        session, analytics_periods.containing("month", dt.date(2026, 11, 15)), tz=dt.UTC
    )
    weeks = analytics_reports.stored_periods(session, "week")
    assert [p.start.isoformat() for p in weeks] == ["2026-12-14", "2026-12-07", "2026-11-30"]
    assert [p.label for p in analytics_reports.stored_periods(session, "month")] == ["Nov 2026"]


def test_a_stored_row_keeps_the_version_of_its_section(session):
    vacancy(session, dt.datetime(2026, 12, 15, 10, tzinfo=dt.UTC))
    analytics_reports.build(session, LAST_WEEK, tz=dt.UTC)
    (row,) = stored(session)
    totals = next(s for s in analytics_reports.SECTIONS if s.key == "totals")
    assert row.data[analytics_reports.VERSION_KEY] == totals.version
    assert totals.current(row)


def outdate(session) -> models.AnalyticsReport:
    """Make the stored row look like one of the first version: old numbers, no version."""
    (row,) = stored(session)
    row.data = {"new": 99, "decisions": 0, "applications": 0, "rejections": 0, "new_by_day": []}
    row.built_at = dt.datetime(2026, 12, 21, 1, tzinfo=dt.UTC)
    session.commit()
    return row


def test_a_row_of_an_older_version_is_counted_again(session):
    vacancy(session, dt.datetime(2026, 12, 15, 10, tzinfo=dt.UTC))
    analytics_reports.build(session, LAST_WEEK, tz=dt.UTC)
    outdate(session)
    assert analytics_reports.build_due(session, now=NOW, tz=dt.UTC) == [LAST_WEEK]
    (row,) = stored(session)
    assert row.data["new"] == 1
    assert row.data["answers"] == 0
    assert analytics_reports.build_due(session, now=NOW, tz=dt.UTC) == []


def test_load_counts_a_row_of_an_older_version_live(session):
    """A report too old for the check to count again still opens with every number."""
    vacancy(session, dt.datetime(2026, 12, 15, 10, tzinfo=dt.UTC))
    analytics_reports.build(session, LAST_WEEK, tz=dt.UTC)
    outdate(session)
    report = analytics_reports.load(session, LAST_WEEK, now=NOW, tz=dt.UTC)
    assert not report.stored
    assert report.data["totals"]["new"] == 1
    assert report.data["totals"]["interviews"] == 0

"""Tests for job_radar.analytics.periods: calendar periods of each length, their labels
and UTC bounds, and the period setting (docs/analytics.md#period).
"""

import datetime as dt
import itertools

import pytest

import job_radar.analytics.periods as analytics_periods
import job_radar.models as models

BANGKOK = dt.timezone(dt.timedelta(hours=7))


def day(text: str) -> dt.date:
    return dt.date.fromisoformat(text)


def period(start: str, end: str) -> analytics_periods.Period:
    return analytics_periods.Period(day(start), day(end))


@pytest.mark.parametrize(
    ("length", "inside", "start", "end"),
    [
        # a Thursday, a Monday and a Sunday of the same week
        ("week", "2026-12-24", "2026-12-21", "2026-12-28"),
        ("week", "2026-12-21", "2026-12-21", "2026-12-28"),
        ("week", "2026-12-27", "2026-12-21", "2026-12-28"),
        # two weeks are counted from Monday 1 January 2024
        ("two_weeks", "2024-01-01", "2024-01-01", "2024-01-15"),
        ("two_weeks", "2024-01-14", "2024-01-01", "2024-01-15"),
        ("two_weeks", "2024-01-15", "2024-01-15", "2024-01-29"),
        ("two_weeks", "2023-12-31", "2023-12-18", "2024-01-01"),
        ("month", "2026-12-24", "2026-12-01", "2027-01-01"),
        ("month", "2024-02-29", "2024-02-01", "2024-03-01"),
    ],
)
def test_containing(length, inside, start, end):
    assert analytics_periods.containing(length, day(inside)) == period(start, end)


def test_two_week_periods_never_overlap():
    found = {analytics_periods.containing("two_weeks", day("2026-01-01") + dt.timedelta(days=n))
             for n in range(140)}  # fmt: skip
    ordered = sorted(found)
    assert all(a.end == b.start for a, b in itertools.pairwise(ordered))
    assert {(p.end - p.start).days for p in ordered} == {14}


def test_previous_steps_back_one_period():
    week = period("2026-12-21", "2026-12-28")
    assert analytics_periods.previous("week", week) == period("2026-12-14", "2026-12-21")
    january = period("2027-01-01", "2027-02-01")
    assert analytics_periods.previous("month", january) == period("2026-12-01", "2027-01-01")


def test_an_unknown_length_is_a_week():
    assert analytics_periods.containing("year", day("2026-12-24")) == period(
        "2026-12-21", "2026-12-28"
    )


@pytest.mark.parametrize(
    ("start", "end", "label"),
    [
        ("2026-12-14", "2026-12-21", "14-20 Dec 2026"),
        ("2026-11-30", "2026-12-07", "30 Nov - 6 Dec 2026"),
        ("2026-12-28", "2027-01-04", "28 Dec 2026 - 3 Jan 2027"),
        ("2026-12-01", "2027-01-01", "Dec 2026"),
    ],
)
def test_label(start, end, label):
    assert period(start, end).label == label


def test_days_and_last_day():
    week = period("2026-12-21", "2026-12-28")
    assert week.last_day == day("2026-12-27")
    assert [d.day for d in week.days] == [21, 22, 23, 24, 25, 26, 27]


def test_bounds_are_local_midnights_in_utc():
    start, end = period("2026-12-21", "2026-12-28").bounds(BANGKOK)
    assert start == dt.datetime(2026, 12, 20, 17, tzinfo=dt.UTC)
    assert end == dt.datetime(2026, 12, 27, 17, tzinfo=dt.UTC)


def test_current_uses_the_local_day():
    # Monday 00:30 in Bangkok is still Sunday in UTC.
    now = dt.datetime(2026, 12, 20, 17, 30, tzinfo=dt.UTC)
    assert analytics_periods.current("week", now, BANGKOK) == period("2026-12-21", "2026-12-28")
    assert analytics_periods.current("week", now, dt.UTC) == period("2026-12-14", "2026-12-21")


def test_finished_only_after_the_last_day():
    week = period("2026-12-14", "2026-12-21")
    assert not week.finished(dt.datetime(2026, 12, 20, 23, 59, tzinfo=dt.UTC), dt.UTC)
    assert week.finished(dt.datetime(2026, 12, 21, tzinfo=dt.UTC), dt.UTC)


def test_local_day_reads_naive_times_as_utc():
    stored = dt.datetime(2026, 12, 20, 18)
    assert analytics_periods.local_day(stored, BANGKOK) == day("2026-12-21")
    assert analytics_periods.local_day(stored, dt.UTC) == day("2026-12-20")


def test_matches_tells_lengths_apart():
    week = period("2026-12-21", "2026-12-28")
    assert analytics_periods.matches("week", week)
    assert not analytics_periods.matches("month", week)


def test_length_setting_defaults_to_a_week_and_is_saved(session):
    assert analytics_periods.load_length(session) == "week"
    analytics_periods.save_length(session, "month")
    assert analytics_periods.load_length(session) == "month"


def test_a_broken_setting_falls_back_to_a_week(session):
    session.add(models.AppSetting(key=analytics_periods.SETTINGS_KEY, value={"period": "year"}))
    session.commit()
    assert analytics_periods.load_length(session) == "week"

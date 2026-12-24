"""Tests for job_radar.analytics.trends: when a share is rising or falling against the
periods before (docs/analytics.md#trend).
"""

import datetime as dt

import job_radar.analytics.periods as analytics_periods
import job_radar.analytics.trends as analytics_trends

WEEK = analytics_periods.Period(dt.date(2026, 12, 7), dt.date(2026, 12, 14))


def test_the_periods_before_the_nearest_first():
    earlier = analytics_trends.earlier(WEEK)
    assert len(earlier) == analytics_trends.PREVIOUS == 4
    assert earlier[0] == analytics_periods.Period(dt.date(2026, 11, 30), dt.date(2026, 12, 7))
    assert earlier[-1].start == dt.date(2026, 11, 9)


def test_a_run_of_days_that_is_no_period_has_nothing_before():
    days = analytics_periods.Period(dt.date(2026, 12, 8), dt.date(2026, 12, 11))
    assert analytics_trends.earlier(days) == []


def test_nothing_before_is_no_trend():
    trend = analytics_trends.compare(5, 10, [])
    assert trend == analytics_trends.Trend(None, None, False, False)
    # periods without vacancies are nothing to compare with either
    assert analytics_trends.compare(5, 10, [(0, 0), (0, 0)]) == trend


def test_rising_is_well_above_the_average_on_enough_vacancies():
    # 40% now against (10% + 0%) / 2
    trend = analytics_trends.compare(4, 10, [(1, 10), (0, 10)])
    assert (trend.before, trend.average) == (10.0, 5.0)
    assert trend.rising and not trend.falling
    # the same shares on two vacancies are not a trend
    assert not analytics_trends.compare(2, 5, [(1, 10), (0, 10)]).rising
    # 30% against 25% is above the average, and not 1.5 times it
    assert not analytics_trends.compare(6, 20, [(5, 20)]).rising


def test_new_is_rising():
    trend = analytics_trends.compare(3, 10, [(0, 10), (0, 10)])
    assert trend.average == 0.0 and trend.rising


def test_falling_is_well_under_the_average_it_would_stand_on():
    # 20% now against 60%: at 60% it would be on 6 of these 10
    trend = analytics_trends.compare(2, 10, [(6, 10), (6, 10)])
    assert trend.falling and not trend.rising
    # gone altogether
    assert analytics_trends.compare(0, 10, [(5, 10)]).falling
    # 50% against 60% is under the average, and not 1.5 times under
    assert not analytics_trends.compare(5, 10, [(6, 10)]).falling


def test_a_rare_one_or_a_small_period_is_not_falling():
    # at its 10% it would be on one vacancy of ten: its absence says nothing
    assert not analytics_trends.compare(0, 10, [(1, 10), (1, 10)]).falling
    # the current period has two vacancies so far: at 50% it would be on one
    assert not analytics_trends.compare(0, 2, [(5, 10)]).falling
    # no vacancy at all in this period
    assert not analytics_trends.compare(0, 0, [(5, 10)]).falling


def test_a_period_without_vacancies_is_left_out_of_the_average():
    trend = analytics_trends.compare(3, 10, [(0, 0), (2, 10)])
    # the period before had nothing to take a share of
    assert trend.before is None and trend.average == 20.0

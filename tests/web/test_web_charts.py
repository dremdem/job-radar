"""Tests for job_radar.web.charts: bars stand on one baseline, stay thin, are scaled to
the highest value and print their values sparingly (docs/analytics.md#charts).
"""

import job_radar.web.charts as web_charts


def points(*values: int) -> list[web_charts.Point]:
    return [web_charts.Point(str(n), f"day {n}", value) for n, value in enumerate(values)]


def test_no_points_no_bars():
    chart = web_charts.bar_chart([])
    assert chart.bars == [] and chart.total == 0


def test_bars_share_the_baseline_and_scale_to_the_highest():
    chart = web_charts.bar_chart(points(2, 4, 1))
    assert chart.baseline == web_charts.HEIGHT - web_charts.BOTTOM
    low, high, lowest = chart.bars
    # the highest bar reaches the top margin, the others in proportion
    assert high.y == web_charts.TOP
    assert chart.baseline - low.y == (chart.baseline - high.y) / 2
    assert chart.baseline - lowest.y == (chart.baseline - high.y) / 4
    assert all(f"V{chart.baseline} Z" in bar.path for bar in chart.bars)
    assert chart.total == 7


def test_bars_are_never_wider_than_the_cap_and_stay_in_their_slot():
    week = web_charts.bar_chart(points(*[1] * 7))
    assert {bar.width for bar in week.bars} == {web_charts.MAX_BAR}
    month = web_charts.bar_chart(points(*[1] * 31))
    for bar in month.bars:
        assert bar.width < web_charts.MAX_BAR
        assert bar.slot_x < bar.x and bar.x + bar.width < bar.slot_x + bar.slot_width
    assert month.bars[-1].slot_x + month.bars[-1].slot_width <= web_charts.WIDTH + 0.5


def test_a_zero_has_no_bar_and_no_value_but_keeps_its_slot():
    chart = web_charts.bar_chart(points(0, 3))
    zero = chart.bars[0]
    assert zero.path == "" and not zero.show_value
    assert zero.slot_width == web_charts.WIDTH / 2


def test_all_zeros_draw_nothing():
    chart = web_charts.bar_chart(points(0, 0, 0))
    assert all(bar.path == "" and not bar.show_value for bar in chart.bars)


def test_values_are_printed_on_every_bar_up_to_two_weeks():
    chart = web_charts.bar_chart(points(*range(1, 15)))
    assert all(bar.show_value for bar in chart.bars)


def test_a_long_chart_prints_only_the_highest_value():
    values = [1] * 31
    values[9] = values[20] = 5
    chart = web_charts.bar_chart(points(*values))
    assert [n for n, bar in enumerate(chart.bars) if bar.show_value] == [9]


def test_a_short_bar_is_rounded_no_more_than_its_height():
    chart = web_charts.bar_chart(points(1000, 1))
    short = chart.bars[1]
    assert 0 < chart.baseline - short.y < web_charts.RADIUS
    # the curve ends at the baseline, not below it
    assert f"V{chart.baseline} Q" in short.path


def test_an_unknown_point_has_no_bar_and_does_not_set_the_scale():
    known = web_charts.Point("a", "a", 4)
    unknown = web_charts.Point("b", "b", 0, known=False)
    chart = web_charts.bar_chart([unknown, known])
    assert chart.bars[0].path == "" and not chart.bars[0].show_value
    assert chart.bars[1].y == web_charts.TOP
    assert chart.total == 4
    # nothing known at all: no bar, no scale to divide by
    assert web_charts.bar_chart([unknown]).bars[0].path == ""


def test_a_chart_can_be_smaller_than_the_default():
    chart = web_charts.bar_chart(points(1, 2, 3), 360, 130)
    assert (chart.width, chart.height) == (360, 130)
    assert chart.baseline == 130 - web_charts.BOTTOM
    assert chart.bars[-1].slot_x + chart.bars[-1].slot_width <= 360.5


def test_a_point_to_come_is_not_drawn_and_not_counted():
    done = web_charts.Point("a", "a", 2)
    to_come = web_charts.Point("b", "b", 0, known=False, pending=True)
    chart = web_charts.bar_chart([done, to_come])
    assert chart.bars[1].path == "" and chart.total == 2
    assert done.counted and not to_come.counted

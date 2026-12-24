"""Geometry of the charts the web UI draws as inline SVG.

``bar_chart`` turns a list of ``Point`` values into a ``BarChart``: where each bar sits,
its rounded outline, which values are printed and what the tooltip says. The templates
only write the numbers out (``_charts.html``), so no chart library and no script is
needed and the layout is covered by tests. See docs/analytics.md#charts.

Usage:
    import job_radar.web.charts as web_charts
"""

import dataclasses

WIDTH = 720
HEIGHT = 180
# room above the tallest bar for its value, and below the baseline for the axis labels
TOP = 22
BOTTOM = 24
MAX_BAR = 24
RADIUS = 4
# With more bars than this only the highest carries its value.
LABEL_ALL = 14


@dataclasses.dataclass(frozen=True)
class Point:
    """One value of a series: its axis label (may be empty), its full name for the
    tooltip and the table, and the number."""

    axis: str
    name: str
    value: int


@dataclasses.dataclass(frozen=True)
class Bar:
    """One drawn bar with its slot (the hover target) and what is printed with it."""

    point: Point
    # the slot: the whole column the bar stands in
    slot_x: float
    slot_width: float
    # the bar itself; an empty path for a zero
    x: float
    y: float
    width: float
    path: str
    show_value: bool

    @property
    def center(self) -> float:
        return round(self.slot_x + self.slot_width / 2, 1)


@dataclasses.dataclass(frozen=True)
class BarChart:
    """A bar chart ready to be written as SVG: the canvas, the baseline and the bars."""

    width: int
    height: int
    baseline: float
    bars: list[Bar]

    @property
    def points(self) -> list[Point]:
        return [bar.point for bar in self.bars]

    @property
    def total(self) -> int:
        return sum(bar.point.value for bar in self.bars)


def _outline(x: float, y: float, width: float, baseline: float) -> str:
    """A bar square at the baseline and rounded at the data end."""
    r = round(min(RADIUS, baseline - y, width / 2), 1)
    right = round(x + width, 1)
    return (
        f"M{x},{baseline} V{round(y + r, 1)} Q{x},{y} {round(x + r, 1)},{y} "
        f"H{round(right - r, 1)} Q{right},{y} {right},{round(y + r, 1)} V{baseline} Z"
    )


def bar_chart(points: list[Point], width: int = WIDTH, height: int = HEIGHT) -> BarChart:
    """Bars from one baseline, scaled to the highest value, at most ``MAX_BAR`` wide."""
    baseline = float(height - BOTTOM)
    if not points:
        return BarChart(width, height, baseline, [])
    slot = width / len(points)
    bar_width = round(min(MAX_BAR, slot * 0.6), 1)
    top = max(point.value for point in points)
    scale = (baseline - TOP) / top if top > 0 else 0.0
    highest = next((n for n, point in enumerate(points) if point.value == top), 0)
    bars = []
    for n, point in enumerate(points):
        x = round(slot * n + (slot - bar_width) / 2, 1)
        y = round(baseline - point.value * scale, 1)
        show = point.value > 0 and (len(points) <= LABEL_ALL or n == highest)
        path = _outline(x, y, bar_width, baseline) if point.value > 0 else ""
        bars.append(Bar(point, round(slot * n, 1), round(slot, 1), x, y, bar_width, path, show))
    return BarChart(width, height, baseline, bars)

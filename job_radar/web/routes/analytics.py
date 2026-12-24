"""Route of the Analytics page: the report of one period next to the period before.

``GET /analytics`` shows the current period, counted live; ``?period=YYYY-MM-DD`` the
period that contains this day: its stored report, or a live count when there is none.
The picker lists the current period and the stored ones of the length chosen in Settings.
``funnel`` and ``applications_context`` prepare the rows and the chart of the Applications
section.
The numbers come from ``analytics.reports``; this module only prepares what the templates
draw. See docs/analytics.md.

Usage:
    import job_radar.web.routes.analytics as routes_analytics
"""

import dataclasses
import datetime as dt
import typing as t

import fastapi
import fastapi.responses as fastapi_responses
import sqlalchemy as sa

import job_radar.analytics.applications as analytics_applications
import job_radar.analytics.periods as analytics_periods
import job_radar.analytics.reports as analytics_reports
import job_radar.analytics.totals as analytics_totals
import job_radar.models as models
import job_radar.web.charts as web_charts
import job_radar.web.deps as web_deps
import job_radar.web.templating as web_templating

router = fastapi.APIRouter()
# How many stored periods the picker lists.
PICKER = 12
_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


@dataclasses.dataclass(frozen=True)
class PickerItem:
    """One period in the picker; ``current`` marks the one counted live."""

    period: analytics_periods.Period
    current: bool


def day_points(by_day: list[list[t.Any]]) -> list[web_charts.Point]:
    """Points for a chart by day. Every day is named on the axis up to two weeks; in a
    longer period only Mondays and the 1st are, so the labels do not run together."""
    points = []
    for iso, value in by_day:
        day = dt.date.fromisoformat(iso)
        name = f"{_WEEKDAYS[day.weekday()]} {day.day}"
        named = len(by_day) <= web_charts.LABEL_ALL or day.weekday() == 0 or day.day == 1
        axis = name if len(by_day) <= web_charts.LABEL_ALL else str(day.day)
        points.append(web_charts.Point(axis if named else "", f"{name}.{day.month:02d}", value))
    return points


@dataclasses.dataclass(frozen=True)
class Stage:
    """One row of a funnel: its count, the bar's width in % of the first stage, and its
    share of the stage before (``None`` for the first)."""

    key: str
    label: str
    count: int
    width: float
    share: int | None = None
    of: str = ""


def funnel(stages: list[tuple[str, str, int]]) -> list[Stage]:
    """Rows for a funnel from (key, label, count), widest first."""
    top = stages[0][2] if stages else 0
    rows = []
    for n, (key, label, count) in enumerate(stages):
        width = round(100 * count / top, 1) if top else 0.0
        if n == 0:
            rows.append(Stage(key, label, count, width))
            continue
        _, before_label, before = stages[n - 1]
        share = round(100 * count / before) if before else None
        rows.append(Stage(key, label, count, width, share, before_label.lower()))
    return rows


def _number(value: float | None) -> int | float | None:
    """A median without a needless ".0"."""
    return int(value) if value is not None and float(value).is_integer() else value


def applications_context(data: dict[str, t.Any], before: dict[str, t.Any]) -> dict[str, t.Any]:
    """What the Applications section draws besides its numbers."""
    points = [
        web_charts.Point(label, label if label == "same day" else f"{label} days", count)
        for label, count in data["histogram"]
    ]
    stages = [
        ("sent", "Sent", data["sent"]),
        ("answered", "Answered", data["answered"]),
        ("interview", "Interview", data["interview"]),
    ]
    return {
        "funnel": funnel(stages),
        "chart": web_charts.bar_chart(points),
        "median": _number(data["median_days"]),
        "median_before": _number(before["median_days"]),
        "waiting_days": analytics_applications.WAITING_DAYS,
    }


@router.get("/analytics", response_class=fastapi_responses.HTMLResponse)
def analytics_page(
    request: fastapi.Request, session: web_deps.SessionDep, period: str = ""
) -> fastapi_responses.HTMLResponse:
    length = analytics_periods.load_length(session)
    current = analytics_periods.current(length)
    try:
        chosen = analytics_periods.containing(length, dt.date.fromisoformat(period))
    except ValueError:
        chosen = current
    if chosen > current:
        chosen = current
    report = analytics_reports.load(session, chosen)
    previous = analytics_reports.load(session, analytics_periods.previous(length, chosen))
    stored = analytics_reports.stored_periods(session, length)[:PICKER]
    context = {
        "report": report,
        "previous": previous,
        "is_current": chosen == current,
        "picker": [PickerItem(current, True)] + [PickerItem(p, False) for p in stored],
        "length_label": analytics_periods.LENGTHS[length],
        "sections": analytics_reports.SECTIONS,
        "empty": session.scalar(sa.select(models.Opportunity.id).limit(1)) is None,
        "totals_numbers": analytics_totals.NUMBERS,
        "new_by_day": web_charts.bar_chart(day_points(report.data["totals"]["new_by_day"])),
        "applications": applications_context(
            report.data["applications"], previous.data["applications"]
        ),
    }
    return web_templating.templates.TemplateResponse(request, "analytics.html", context)

"""Route of the Analytics page: the report of one period next to the period before.

``GET /analytics`` shows the current period, counted live; ``?period=YYYY-MM-DD`` the
period that contains this day: its stored report, or a live count when there is none.
The picker lists the current period and the stored ones of the length chosen in Settings.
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
    stored = analytics_reports.stored_periods(session, length)[:PICKER]
    context = {
        "report": report,
        "previous": analytics_reports.load(session, analytics_periods.previous(length, chosen)),
        "is_current": chosen == current,
        "picker": [PickerItem(current, True)] + [PickerItem(p, False) for p in stored],
        "length_label": analytics_periods.LENGTHS[length],
        "sections": analytics_reports.SECTIONS,
        "empty": session.scalar(sa.select(models.Opportunity.id).limit(1)) is None,
        "totals_numbers": analytics_totals.NUMBERS,
        "new_by_day": web_charts.bar_chart(day_points(report.data["totals"]["new_by_day"])),
    }
    return web_templating.templates.TemplateResponse(request, "analytics.html", context)

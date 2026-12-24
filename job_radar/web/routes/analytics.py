"""Routes of the Analytics page: the report of one period next to the period before.

``GET /analytics`` shows the current period, counted live; ``?period=YYYY-MM-DD`` the
period that contains this day: its stored report, or a live count when there is none.
The picker lists the current period and the stored ones of the length chosen in Settings.
``?sort=<column>`` sorts the tables of the Sources section.
``?role=<key>`` narrows the Technologies section to the vacancies of one role.
``GET /analytics/vacancies?period=...&group=...`` lists the vacancies behind one number
of the Vacancies section, ``GET /analytics/technologies?period=...&technology=...`` the
ones behind a number of the Technologies section.

The numbers come from ``analytics.reports``; this module only prepares what the templates
draw, one ``<section>_context`` per section that needs more than its numbers: the small
charts of the dynamics, ``funnel`` rows, sorted source rows, the bars of the ignore
reasons, the chart of the applications, the tables of the technologies, the bars of the
learning ranking.
See docs/analytics.md.

Usage:
    import job_radar.web.routes.analytics as routes_analytics
"""

import collections.abc as cabc
import dataclasses
import datetime as dt
import typing as t
import urllib.parse as urllib_parse

import fastapi
import fastapi.responses as fastapi_responses
import sqlalchemy as sa
import sqlalchemy.orm as sa_orm

import job_radar.ai.claude.runner as jr_claude_runner
import job_radar.analytics.advice as analytics_advice
import job_radar.analytics.applications as analytics_applications
import job_radar.analytics.calibration as analytics_calibration
import job_radar.analytics.cv as analytics_cv
import job_radar.analytics.cv_advice as analytics_cv_advice
import job_radar.analytics.cv_variants as analytics_cv_variants
import job_radar.analytics.dynamics as analytics_dynamics
import job_radar.analytics.ignore_reasons as analytics_ignore_reasons
import job_radar.analytics.learning as analytics_learning
import job_radar.analytics.periods as analytics_periods
import job_radar.analytics.reports as analytics_reports
import job_radar.analytics.sources as analytics_sources
import job_radar.analytics.technologies as analytics_technologies
import job_radar.analytics.titles as analytics_titles
import job_radar.analytics.totals as analytics_totals
import job_radar.analytics.trends as analytics_trends
import job_radar.analytics.vacancies as analytics_vacancies
import job_radar.jobs.pipeline as jobs_pipeline
import job_radar.models as models
import job_radar.profile.skills as profile_skills
import job_radar.profile.titles as profile_titles
import job_radar.profile.variants as profile_variants
import job_radar.review.reasons as review_reasons
import job_radar.scoring.skills as scoring_skills
import job_radar.web.charts as web_charts
import job_radar.web.deps as web_deps
import job_radar.web.templating as web_templating

router = fastapi.APIRouter()
# How many stored periods the picker lists.
PICKER = 12
_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
# The charts of the Dynamics section stand three in a row: their size, up to how many
# days or periods each gets its full name on the axis, and what each number counts.
SMALL_CHART = (360, 130)
NARROW_NAMES = 7
QUEUE_LABEL = "To review at the end"
DYNAMICS_UNITS = {
    "new": "vacancies",
    "decisions": "decisions",
    "applications": "applications",
    "answers": "first answers",
    "rejections": "rejections",
}


@dataclasses.dataclass(frozen=True)
class PickerItem:
    """One period in the picker; ``current`` marks the one counted live."""

    period: analytics_periods.Period
    current: bool


@dataclasses.dataclass(frozen=True)
class CvLink:
    """One CV in the row of names of the CV section; ``chosen`` marks the one the
    section is about."""

    name: str
    href: str
    chosen: bool


def day_points(
    by_day: list[list[t.Any]], narrow: bool = False, today: dt.date | None = None
) -> list[web_charts.Point]:
    """Points for a chart by day. Every day is named on the axis up to two weeks (in a
    ``narrow`` chart up to one week, and a second week gets its day numbers); in a longer
    period only Mondays and the 1st are, so the labels do not run together. A day
    without a number is unknown, or not there yet when it comes after ``today``."""
    names = NARROW_NAMES if narrow else web_charts.LABEL_ALL
    points = []
    for iso, value in by_day:
        day = dt.date.fromisoformat(iso)
        name = f"{_WEEKDAYS[day.weekday()]} {day.day}"
        if len(by_day) <= names:
            axis = name
        elif len(by_day) <= web_charts.LABEL_ALL or day.weekday() == 0 or day.day == 1:
            axis = str(day.day)
        else:
            axis = ""
        points.append(
            web_charts.Point(
                axis,
                f"{name}.{day.month:02d}",
                value or 0,
                known=value is not None,
                pending=value is None and today is not None and day > today,
            )
        )
    return points


def period_points(
    rows: list[dict[str, t.Any]], key: str, months: bool = False
) -> list[web_charts.Point]:
    """Points for a chart by period, the chosen period last: it is the one drawn in full
    colour, every other one is a link to its report. A number that was not recorded is
    unknown, not zero. A period is named on the axis by its first day, or by its month
    when the periods are ``months``; with more than ``NARROW_NAMES`` periods every second
    one is named, counted from the last."""
    points = []
    for n, row in enumerate(rows):
        last = n == len(rows) - 1
        start = dt.date.fromisoformat(row["start"])
        axis = start.strftime("%b") if months else f"{start.day}.{start.month:02d}"
        named = len(rows) <= NARROW_NAMES or (len(rows) - 1 - n) % 2 == 0
        points.append(
            web_charts.Point(
                axis if named else "",
                row["label"] if row["finished"] else f"{row['label']}, so far",
                row[key] or 0,
                href="" if last else f"/analytics?period={row['start']}#section-dynamics",
                known=row[key] is not None,
                muted=not last,
            )
        )
    return points


@dataclasses.dataclass(frozen=True)
class Series:
    """One number of the Dynamics section: its two charts, by period and by day."""

    key: str
    label: str
    unit: str
    periods: web_charts.BarChart
    days: web_charts.BarChart


def _day_name(iso: str) -> str:
    day = dt.date.fromisoformat(iso)
    return f"{_WEEKDAYS[day.weekday()]} {day.day}.{day.month:02d}"


def queue_points(rows: list[dict[str, t.Any]], months: bool = False) -> list[web_charts.Point]:
    """``period_points`` for the size of the queue: a finished period whose last recorded
    day is not its last day says which day the size is of."""
    points = period_points(rows, analytics_dynamics.QUEUE, months)
    named = []
    for row, point in zip(rows, points, strict=True):
        end = dt.date.fromisoformat(row["end"]) - dt.timedelta(days=1)
        early = row["finished"] and row["queue_day"] and row["queue_day"] != end.isoformat()
        name = f"{point.name}, on {_day_name(row['queue_day'])}" if early else point.name
        named.append(dataclasses.replace(point, name=name))
    return named


def dynamics_context(data: dict[str, t.Any], length: str) -> dict[str, t.Any]:
    """What the Dynamics section draws: two small charts per number, the tables with the
    same numbers, and whether there is anything to draw at all."""
    months = length == "month"
    queue = analytics_dynamics.QUEUE
    today = dt.date.fromisoformat(data["today"])
    series = [
        Series(
            key,
            analytics_totals.NUMBERS[key],
            DYNAMICS_UNITS[key],
            web_charts.bar_chart(period_points(data["periods"], key, months), *SMALL_CHART),
            web_charts.bar_chart(day_points(data["by_day"][key], narrow=True), *SMALL_CHART),
        )
        for key in analytics_dynamics.SERIES
    ]
    series.append(
        Series(
            queue,
            QUEUE_LABEL,
            "vacancies",
            web_charts.bar_chart(queue_points(data["periods"], months), *SMALL_CHART),
            web_charts.bar_chart(
                day_points(data["by_day"][queue], narrow=True, today=today), *SMALL_CHART
            ),
        )
    )
    keys = [one.key for one in series]
    since = data["queue_since"]
    return {
        "series": series,
        "periods": data["periods"],
        "days": [
            (point.name, [one.days.points[n] for one in series])
            for n, point in enumerate(series[0].days.points)
        ],
        "length": analytics_periods.LENGTHS[length].lower(),
        "empty": not any(row[key] for row in data["periods"] for key in keys),
        "unknown": any(row["decisions"] is None for row in data["periods"]),
        "queue_unknown": any(
            not point.known and not point.pending
            for point in series[-1].periods.points + series[-1].days.points
        ),
        "queue_since": dt.date.fromisoformat(since) if since else None,
    }


@dataclasses.dataclass(frozen=True)
class Stage:
    """One row of a funnel: its count, the bar's width in % of the first stage, its share
    of the stage before (``None`` for the first, and when that stage is empty), the same
    two numbers of the period before, and the list the count links to, if any."""

    key: str
    label: str
    count: int
    width: float
    share: int | None = None
    of: str = ""
    before: int | None = None
    share_before: int | None = None
    href: str = ""


def _share(count: int, whole: int) -> int | None:
    return round(100 * count / whole) if whole else None


def funnel(
    stages: list[tuple[str, str, int]],
    before: dict[str, int] | None = None,
    href: cabc.Callable[[str], str] | None = None,
) -> list[Stage]:
    """Rows for a funnel from (key, label, count), widest first. ``before`` has the counts
    of the period before by key; ``href`` gives the link of a stage."""
    top = stages[0][2] if stages else 0
    rows = []
    for n, (key, label, count) in enumerate(stages):
        above_key, above_label, above = stages[n - 1] if n else ("", "", 0)
        was = before.get(key) if before else None
        rows.append(
            Stage(
                key,
                label,
                count,
                width=round(100 * count / top, 1) if top else 0.0,
                share=_share(count, above) if n else None,
                of=above_label.lower(),
                before=was,
                share_before=_share(was, before.get(above_key, 0))
                if n and before and was
                else None,
                href=href(key) if href else "",
            )
        )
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
        "funnel": funnel(stages, before),
        "chart": web_charts.bar_chart(points),
        "median": _number(data["median_days"]),
        "median_before": _number(before["median_days"]),
        "waiting_days": analytics_applications.WAITING_DAYS,
    }


def _list_href(period: analytics_periods.Period, group: str) -> str:
    return f"/analytics/vacancies?period={period.start.isoformat()}&group={group}"


def vacancies_context(
    period: analytics_periods.Period, data: dict[str, int], before: dict[str, int]
) -> dict[str, t.Any]:
    """What the Vacancies section draws: the funnel and the groups outside it, every count
    with the link to its list."""
    stages = [(key, label, data[key]) for key, (label, _) in analytics_vacancies.STAGES.items()]
    return {
        "funnel": funnel(stages, before, lambda key: _list_href(period, key)),
        "outside": [
            (key, label, _list_href(period, key))
            for key, (label, _) in analytics_vacancies.OUTSIDE.items()
        ],
    }


@dataclasses.dataclass(frozen=True)
class Column:
    """A column of the Sources tables: its header, the link that sorts by it and whether
    the tables are sorted by it now."""

    key: str
    header: str
    href: str
    active: bool


DEFAULT_SORT = "new"


def _sorted(rows: list[dict[str, t.Any]], sort: str) -> list[dict[str, t.Any]]:
    """Largest first, rows without the number last; ties by name."""
    return sorted(
        rows,
        key=lambda row: (row[sort] is None, -(row[sort] or 0), row["label"].casefold()),
    )


def sources_context(
    period: analytics_periods.Period,
    data: dict[str, t.Any],
    before: dict[str, t.Any],
    sort: str,
) -> dict[str, t.Any]:
    """What the Sources section draws: the rows of both tables sorted by the chosen
    column, each with its New of the period before, and the sortable headers."""
    sort = sort if sort in analytics_sources.COLUMNS else DEFAULT_SORT
    link = f"/analytics?period={period.start.isoformat()}&sort="

    def with_before(now: list[dict[str, t.Any]], was: list[dict[str, t.Any]]) -> list[dict]:
        new_before = {row["key"]: row["new"] for row in was}
        gone = [
            row | {"new_before": row["new"], "gone": True}
            for row in was
            if row["new"] and row["key"] not in {one["key"] for one in now}
        ]
        rows = [row | {"new_before": new_before.get(row["key"], 0)} for row in now]
        return _sorted(rows, sort) + sorted(gone, key=lambda row: row["label"].casefold())

    return {
        "rows": with_before(data["rows"], before["rows"]),
        "channels": with_before(data["channels"], before["channels"]),
        "columns": [
            Column(key, header, f"{link}{key}#section-sources", key == sort)
            for key, header in analytics_sources.COLUMNS.items()
        ],
    }


def ignore_reasons_context(data: dict[str, t.Any], before: dict[str, t.Any]) -> dict[str, t.Any]:
    """What the Ignore reasons section draws: each group with its bar (in % of the largest
    group) and its share in the period before, the origins, the disagreements."""
    share_before = {group["key"]: group["share"] for group in before["groups"]}
    top = max((group["count"] for group in data["groups"]), default=0)
    return {
        "groups": [
            group
            | {
                "width": round(100 * group["count"] / top, 1) if top else 0.0,
                "share_before": share_before.get(group["key"], 0) if before["total"] else None,
            }
            for group in data["groups"]
        ],
        "origins": review_reasons.ORIGINS,
        "disagreements": [
            (key, label, data["disagree"][key])
            for key, (label, _, _) in analytics_ignore_reasons.DISAGREEMENTS.items()
        ],
    }


def titles_context(data: dict[str, t.Any]) -> dict[str, t.Any]:
    """What the Who is wanted section draws: each role with its bar, in % of the largest
    role."""
    top = max((role["count"] for role in data["roles"]), default=0)
    return {
        "roles": [
            role | {"width": round(100 * role["count"] / top, 1) if top else 0.0}
            for role in data["roles"]
        ],
        "previous": analytics_titles.PREVIOUS,
        "factor": analytics_titles.RISING_FACTOR,
    }


# How many technologies the first table of the Technologies section has, and how many
# of a category its closed line names.
TECHNOLOGIES_LISTED = 20
CATEGORY_NAMED = 3
# What the list behind a number can be narrowed to: requirement -> label.
ASKED_AS = {scoring_skills.REQUIRED: "Required", scoring_skills.NICE: "Nice to have"}


@dataclasses.dataclass(frozen=True)
class Category:
    """One category of the skills dictionary in the Technologies section: the entries of
    the period that belong to it, the most asked first."""

    key: str
    label: str
    technology: bool
    rows: list[dict[str, t.Any]]


def technologies_context(
    period: analytics_periods.Period, data: dict[str, t.Any]
) -> dict[str, t.Any]:
    """What the Technologies section draws: the most asked technologies, every entry by
    category, each with its bar (in % of the most asked one), the roles to narrow by and
    the start of the links to the lists."""
    start = period.start.isoformat()
    role = data["role"]
    top = max((row["count"] for row in data["rows"]), default=0)
    rows = [
        row | {"width": round(100 * row["count"] / top, 1) if top else 0.0} for row in data["rows"]
    ]
    categories = [
        Category(
            key,
            label,
            key not in profile_skills.NOT_TECHNOLOGY,
            [row for row in rows if row["category"] == key],
        )
        for key, label in profile_skills.CATEGORIES.items()
    ]
    return {
        "data": data,
        "top": [row for row in rows if row["technology"]][:TECHNOLOGIES_LISTED],
        "categories": [category for category in categories if category.rows],
        "named": CATEGORY_NAMED,
        "href": f"/analytics/technologies?period={start}",
        "role_query": f"&role={role}" if role else "",
        "roles_href": f"/analytics?period={start}",
        "top_size": analytics_technologies.TOP,
        "pair_min": analytics_technologies.PAIR_MIN,
        "factor": analytics_trends.FACTOR,
        "minimum": analytics_trends.MIN,
    }


def advice_context(
    row: models.AnalyticsReport | None, before: list[str], is_current: bool
) -> dict[str, t.Any]:
    """What is drawn of Claude's conclusion on what to learn: its state (``current``: the
    period is not over, ``none``: nothing was written), and for a written one the
    recommendations, each marked new when the conclusion of the period before did not
    have it."""
    if row is None:
        return {"state": "current" if is_current else "none"}
    data = row.data
    return {
        "state": data.get("state"),
        "summary": data.get("summary", ""),
        "items": [
            item | {"new": bool(before) and item["technology"] not in before}
            for item in data.get("recommendations") or []
        ],
        "model": data.get("model"),
        "prompt_version": data.get("prompt_version"),
        "cost_usd": data.get("cost_usd"),
        "built_at": row.built_at,
        "error": data.get("error", ""),
        "attempts": data.get("attempts", 0),
        "tries": analytics_advice.ATTEMPTS,
    }


def claude_runner(request: fastapi.Request) -> jr_claude_runner.Runner | None:
    """What runs Claude for a request: the runner the app was made with, or Claude Code
    as the settings name it; ``None`` when Claude is switched off or not installed."""
    settings = request.app.state.settings
    if not settings.claude_worker:
        return None
    return request.app.state.claude_runner or jobs_pipeline.claude_cli(settings)


class CvChoice(t.NamedTuple):
    """The CV the two CV blocks of the page are about: the one picked with ``?cv=``,
    else the default one; and what there is to pick from."""

    variant: profile_variants.Variant | None
    is_default: bool
    names: list[str]

    @property
    def other(self) -> str | None:
        """The name of the CV when it is not the default one: what its advice is
        stored and run under."""
        return self.variant.name if self.variant is not None and not self.is_default else None

    def job_key(self, period: analytics_periods.Period) -> tuple[dt.date, str | None]:
        return period.start, self.other


def cv_choice(request: fastapi.Request, session: sa_orm.Session, name: str = "") -> CvChoice:
    paths = profile_variants.Paths.of(request.app.state.settings)
    variant, is_default = profile_variants.picked(session, name or None, paths)
    return CvChoice(variant, is_default, [one.name for one in profile_variants.found(paths)])


def cv_advice_context(
    request: fastapi.Request,
    session: sa_orm.Session,
    period: analytics_periods.Period,
    is_current: bool,
    choice: CvChoice | None = None,
) -> dict[str, t.Any]:
    """What is drawn of Claude's advice on the CV for a period: its state (``running``
    while the button's run is going, ``none`` when nothing was written), the changes of
    a written one, whether the CV has changed since, and whether Claude can be asked.
    ``choice``: the CV it is about, the default one when not given."""
    settings = request.app.state.settings
    job = request.app.state.advice_job
    choice = choice or cv_choice(request, session)
    row = analytics_cv_advice.load(session, period, choice.other)
    data = row.data if row is not None else {}
    cv = choice.variant.cv if choice.variant is not None else None
    name = choice.variant.name if choice.variant is not None else None
    key = choice.job_key(period)
    context = {
        "state": "running" if job.running(key) else data.get("state", "none"),
        "period": period.start.isoformat(),
        "is_current": is_current,
        # the CV the block is about, by name when there are several
        "cv": name if len(choice.names) > 1 else None,
        "other": choice.other,
        "note": job.said(key),
        "can_ask": cv is not None and claude_runner(request) is not None,
        "claude_off": not settings.claude_worker,
        "tries": analytics_cv_advice.ATTEMPTS,
        "error": data.get("error", ""),
        "attempts": data.get("attempts", 0),
    }
    if data.get("state") == analytics_cv_advice.DONE:
        context |= {
            "summary": data.get("summary", ""),
            "changes": data.get("changes") or [],
            "dropped": data.get("dropped", 0),
            "partial": bool(data.get("partial")),
            "stale": cv is not None and data.get("cv_digest") != cv.digest,
            "digest": data.get("cv_digest"),
            # written for another CV: the default one was another then
            "written_for": written if (written := data.get("cv_variant")) != name else None,
            "model": data.get("model"),
            "prompt_version": data.get("prompt_version"),
            "cost_usd": data.get("cost_usd"),
            "built_at": row.built_at,
        }
    return context


def learning_context(
    data: dict[str, t.Any], before: dict[str, t.Any] | None, advice: dict[str, t.Any]
) -> dict[str, t.Any]:
    """What the What to learn section draws: each place with its bar (in % of the first
    place) and whether it is new in the advice against the period before, the names that
    left the advice, the numbers of the formula, and Claude's conclusion."""
    compared = bool(before and before["total"])
    was = before["top"] if before and compared else []
    top = max((row["points"] for row in data["rows"]), default=0)
    return {
        "rows": [
            row
            | {
                "width": round(100 * row["points"] / top, 1) if top else 0.0,
                "new": compared and row["name"] in data["top"] and row["name"] not in was,
            }
            for row in data["rows"]
        ],
        "gone": [name for name in was if name not in data["top"]],
        "advice": advice,
        "advised": analytics_learning.TOP,
        "unlock_weight": analytics_learning.UNLOCK_WEIGHT,
        "rising": analytics_learning.RISING,
        "falling": analytics_learning.FALLING,
        "levels": analytics_learning.LEVELS,
    }


def _chosen(session: sa_orm.Session, period: str) -> tuple[str, analytics_periods.Period, bool]:
    """The length from Settings, the period that contains the day asked for (the current
    one for a bad or future day) and whether it is the current one."""
    length = analytics_periods.load_length(session)
    current = analytics_periods.current(length)
    try:
        chosen = analytics_periods.containing(length, dt.date.fromisoformat(period))
    except ValueError:
        chosen = current
    chosen = min(chosen, current)
    return length, chosen, chosen == current


@router.get("/analytics/vacancies", response_class=fastapi_responses.HTMLResponse)
def analytics_vacancies_page(
    request: fastapi.Request,
    session: web_deps.SessionDep,
    period: str = "",
    group: str = "arrived",
) -> fastapi_responses.HTMLResponse:
    """The vacancies behind one number of the Vacancies section."""
    if group not in analytics_vacancies.GROUPS:
        raise fastapi.HTTPException(status_code=404, detail="Unknown group")
    _, chosen, is_current = _chosen(session, period)
    context = {
        "period": chosen,
        "is_current": is_current,
        "group": group,
        "label": analytics_vacancies.GROUPS[group][0],
        "groups": {key: label for key, (label, _) in analytics_vacancies.GROUPS.items()},
        "vacancies": analytics_vacancies.listing(session, chosen, group),
    }
    return web_templating.templates.TemplateResponse(request, "analytics_vacancies.html", context)


@router.get("/analytics/technologies", response_class=fastapi_responses.HTMLResponse)
def analytics_technologies_page(
    request: fastapi.Request,
    session: web_deps.SessionDep,
    period: str = "",
    technology: str = "",
    role: str = "",
    requirement: str = "",
    other: t.Annotated[str, fastapi.Query(alias="with")] = "",
) -> fastapi_responses.HTMLResponse:
    """The vacancies behind one number of the Technologies section."""
    skill = profile_skills.by_name(technology)
    together = profile_skills.by_name(other) if other else None
    known = skill is not None and (together is not None or not other)
    if not known or (role and role not in profile_titles.ROLES):
        raise fastapi.HTTPException(status_code=404, detail="Unknown technology or role")
    if requirement and requirement not in ASKED_AS:
        raise fastapi.HTTPException(status_code=404, detail="Unknown requirement")
    _, chosen, is_current = _chosen(session, period)
    context = {
        "period": chosen,
        "is_current": is_current,
        "technology": skill.name,
        "other": together.name if together else "",
        "role": role,
        "role_label": profile_titles.ROLES.get(role, ""),
        "requirement": requirement,
        "asked_as": ASKED_AS,
        "vacancies": analytics_technologies.listing(
            session,
            chosen,
            skill.name,
            role=role or None,
            requirement=requirement or None,
            other=together.name if together else None,
        ),
    }
    return web_templating.templates.TemplateResponse(
        request, "analytics_technologies.html", context
    )


@router.get("/analytics", response_class=fastapi_responses.HTMLResponse)
def analytics_page(
    request: fastapi.Request,
    session: web_deps.SessionDep,
    period: str = "",
    sort: str = "",
    role: str = "",
    cv: str = "",
) -> fastapi_responses.HTMLResponse:
    length, chosen, is_current = _chosen(session, period)
    choice = cv_choice(request, session, cv)
    # the section was counted for the default CV; another one is counted on its own
    cv_data = analytics_cv.build(session, chosen, cv=choice.variant.cv) if choice.other else None
    current = analytics_periods.current(length)
    report = analytics_reports.load(session, chosen)
    previous = analytics_reports.load(
        session, analytics_periods.previous(length, chosen), before=True
    )
    stored = analytics_reports.stored_periods(session, length)[:PICKER]
    context = {
        "report": report,
        "previous": previous,
        "is_current": is_current,
        "picker": [PickerItem(current, True)] + [PickerItem(p, False) for p in stored],
        "length_label": analytics_periods.LENGTHS[length],
        "sections": analytics_reports.SECTIONS,
        "empty": session.scalar(sa.select(models.Opportunity.id).limit(1)) is None,
        "totals_numbers": analytics_totals.NUMBERS,
        "dynamics": dynamics_context(report.data["dynamics"], length),
        "log_start": analytics_totals.log_start(session),
        "vacancies": vacancies_context(
            chosen, report.data["vacancies"], previous.data["vacancies"]
        ),
        "sources": sources_context(chosen, report.data["sources"], previous.data["sources"], sort),
        "ignore_reasons": ignore_reasons_context(
            report.data["ignore_reasons"], previous.data["ignore_reasons"]
        ),
        "titles": titles_context(report.data["titles"]),
        "technologies": technologies_context(
            chosen,
            analytics_technologies.build(session, chosen, role=role)
            if role in profile_titles.ROLES
            else report.data["technologies"],
        ),
        "learning": learning_context(
            report.data["learning"],
            previous.data.get("learning"),
            advice_context(
                None if is_current else analytics_advice.load(session, chosen),
                analytics_advice.recommended(analytics_advice.load(session, previous.period)),
                is_current,
            ),
        ),
        "calibration": {
            "ripe_days": analytics_calibration.RIPE_DAYS,
            "min_band": analytics_calibration.MIN_BAND,
        },
        "cv_variants": {
            "ripe_days": analytics_cv_variants.RIPE_DAYS,
            "min_applications": analytics_cv_variants.MIN_APPLICATIONS,
        },
        "cv_advice": cv_advice_context(request, session, chosen, is_current, choice),
        "cv": {
            "data": cv_data,
            "variants": [
                CvLink(
                    name,
                    f"/analytics?period={chosen.start.isoformat()}&cv={urllib_parse.quote(name)}"
                    "#section-cv",
                    choice.variant is not None and name == choice.variant.name,
                )
                for name in choice.names
            ]
            if len(choice.names) > 1
            else [],
            "href": f"/analytics/technologies?period={chosen.start.isoformat()}",
            "min": analytics_cv.MIN,
            "keyword_min": analytics_cv.KEYWORD_MIN,
            "rare_share": f"{analytics_cv.RARE_SHARE:g}",
        },
        "applications": applications_context(
            report.data["applications"], previous.data["applications"]
        ),
    }
    return web_templating.templates.TemplateResponse(request, "analytics.html", context)


@router.get("/analytics/cv/advice", response_class=fastapi_responses.HTMLResponse)
def cv_advice_block(
    request: fastapi.Request, session: web_deps.SessionDep, period: str = "", cv: str = ""
) -> fastapi_responses.HTMLResponse:
    """The block of Claude's advice on the CV alone: what the page polls while a run of
    the button is going."""
    _, chosen, is_current = _chosen(session, period)
    choice = cv_choice(request, session, cv)
    context = {"cv_advice": cv_advice_context(request, session, chosen, is_current, choice)}
    return web_templating.templates.TemplateResponse(request, "_analytics_cv_advice.html", context)


@router.post("/analytics/cv/advice", response_class=fastapi_responses.HTMLResponse)
def ask_cv_advice(
    request: fastapi.Request,
    session: web_deps.SessionDep,
    job: web_deps.AdviceJobDep,
    settings: web_deps.SettingsDep,
    period: t.Annotated[str, fastapi.Form()] = "",
    cv: t.Annotated[str, fastapi.Form()] = "",
) -> fastapi_responses.HTMLResponse:
    """Ask Claude now for the advice on the CV as it is, for the period of the page
    (docs/analytics.md#the-advice-by-claude) and, of several CVs, the one picked there.
    The run goes on in the background; the answer is the block, which polls until it is
    over."""
    _, chosen, is_current = _chosen(session, period)
    choice = cv_choice(request, session, cv)
    runner = claude_runner(request)
    if runner is not None and choice.variant is not None:
        factory = request.app.state.session_factory
        name = choice.variant.name

        def work() -> str:
            with factory() as own:
                outcome = jobs_pipeline.cv_advice_now(own, settings, runner, chosen, name)
            if outcome.state == analytics_cv_advice.WAITING:
                return "Claude's usage limit is reached: nothing was asked. Try again later."
            if outcome.state == analytics_cv_advice.NOTHING:
                return f"Nothing was asked: {outcome.detail}."
            if outcome.state == analytics_cv_advice.FAILED:
                return f"Claude could not write it: {outcome.detail}."
            return ""

        job.start(choice.job_key(chosen), work)
    context = {"cv_advice": cv_advice_context(request, session, chosen, is_current, choice)}
    return web_templating.templates.TemplateResponse(request, "_analytics_cv_advice.html", context)

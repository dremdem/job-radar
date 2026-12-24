"""Analytics reports: the sections, and their stored results for finished periods.

``SECTIONS`` is the registry: each ``Section`` has a key, a title and a function that
counts its numbers for a ``Period``; a ``live`` section is never stored (a ``composed``
one reads the stored reports of the others instead), and a raised ``version`` makes the
stored rows count again. ``compute`` runs them live. ``build``
stores the result of a finished period in ``AnalyticsReport``, once per section;
``build_due`` does that for every finished period that has no report yet (the server
calls it on start, the sync as its last step). ``load`` gives the page a ``Report``: the
stored one for a finished period, a live count otherwise. See docs/analytics.md#reports.

Usage:
    import job_radar.analytics.reports as analytics_reports
"""

import collections.abc as cabc
import dataclasses
import datetime as dt
import typing as t

import sqlalchemy as sa
import sqlalchemy.exc as sa_exc
import sqlalchemy.orm as sa_orm

import job_radar.analytics.applications as analytics_applications
import job_radar.analytics.calibration as analytics_calibration
import job_radar.analytics.cv as analytics_cv
import job_radar.analytics.cv_variants as analytics_cv_variants
import job_radar.analytics.dynamics as analytics_dynamics
import job_radar.analytics.ignore_reasons as analytics_ignore_reasons
import job_radar.analytics.learning as analytics_learning
import job_radar.analytics.periods as analytics_periods
import job_radar.analytics.sources as analytics_sources
import job_radar.analytics.technologies as analytics_technologies
import job_radar.analytics.titles as analytics_titles
import job_radar.analytics.totals as analytics_totals
import job_radar.analytics.vacancies as analytics_vacancies
import job_radar.models as models

# How many past periods the first run stores at most: the 12 the page's picker lists and
# the 11 before the oldest of them, which its Dynamics section draws.
BACKFILL = 23

# Where a stored row keeps the version of its section; rows without it are version 1.
VERSION_KEY = models.AnalyticsReport.VERSION_KEY
Build = cabc.Callable[
    [sa_orm.Session, analytics_periods.Period, dt.tzinfo | None], dict[str, t.Any]
]


@dataclasses.dataclass(frozen=True)
class Section:
    """One part of the report: its key (the ``kind`` of a stored row and the name of its
    template), its title on the page and the function that counts it."""

    key: str
    title: str
    build: Build
    # Counted from the data as it is now and never stored: for numbers that keep changing
    # after the period is over, like what became of its applications.
    live: bool = False
    # Raised when the section counts something new: a stored row of a lower version is
    # counted again by ``build`` and is not shown by ``load``.
    version: int = 1
    # A live section put together from the stored reports of other sections: on a stored
    # report the page does not mark it as counted from the data as it is now.
    composed: bool = False
    # Needs no period before next to it: it compares itself with the periods before, or
    # counts over all of them. The page does not count it once more for the period before
    # (``load`` with ``before=True`` leaves it out).
    self_contained: bool = False

    def current(self, row: models.AnalyticsReport | None) -> bool:
        """Whether this stored row holds what the section counts now."""
        return row is not None and row.version >= self.version


SECTIONS: list[Section] = [
    Section(
        analytics_totals.KEY, "Totals", analytics_totals.build, version=analytics_totals.VERSION
    ),
    Section("dynamics", "Dynamics", analytics_dynamics.build, live=True, composed=True),
    Section("vacancies", "Vacancies of the period", analytics_vacancies.build, live=True),
    Section("sources", "Sources", analytics_sources.build, live=True),
    Section("ignore_reasons", "Ignore reasons", analytics_ignore_reasons.build, live=True),
    Section("applications", "Applications of the period", analytics_applications.build, live=True),
    # every application up to the period's end: did the numbers of the queue say it?
    Section(
        "calibration",
        "Do the scores predict the answer",
        analytics_calibration.build,
        live=True,
        self_contained=True,
    ),
    # and the same applications by the CV that went out with each
    Section(
        "cv_variants",
        "Which CV gets answers",
        analytics_cv_variants.build,
        live=True,
        self_contained=True,
    ),
    # the market after the search: every vacancy that arrived, by what its title says
    Section("titles", "Who is wanted", analytics_titles.build, live=True, self_contained=True),
    # and by what its description asks for
    Section(
        "technologies",
        "Technologies",
        analytics_technologies.build,
        live=True,
        self_contained=True,
    ),
    # and what of it the profile lacks, ranked
    Section("learning", "What to learn", analytics_learning.build, live=True),
    # and what of it the text of the CV does not say: read as the CV is now
    Section("cv", "Your CV against the market", analytics_cv.build, live=True, self_contained=True),
]


@dataclasses.dataclass
class Report:
    """What the page shows for one period: the data of each section by key, and when it
    was stored (``None``: counted live)."""

    period: analytics_periods.Period
    data: dict[str, dict[str, t.Any]]
    built_at: dt.datetime | None = None

    @property
    def stored(self) -> bool:
        return self.built_at is not None


def _rows(
    session: sa_orm.Session, period: analytics_periods.Period
) -> dict[str, models.AnalyticsReport]:
    rows = session.scalars(
        sa.select(models.AnalyticsReport).where(
            models.AnalyticsReport.period_start == period.start,
            models.AnalyticsReport.period_end == period.end,
        )
    )
    return {row.kind: row for row in rows}


def compute(
    session: sa_orm.Session, period: analytics_periods.Period, tz: dt.tzinfo | None = None
) -> dict[str, dict[str, t.Any]]:
    """Every section counted now, by key."""
    return {section.key: section.build(session, period, tz) for section in SECTIONS}


def build(
    session: sa_orm.Session,
    period: analytics_periods.Period,
    *,
    rebuild: bool = False,
    tz: dt.tzinfo | None = None,
) -> list[str]:
    """Store the sections of ``period`` that are not stored yet, or stored by an older
    version of the section (all of them with ``rebuild``); live sections are never
    stored. Returns the keys stored. Whether the period is finished is the caller's
    question."""
    rows = _rows(session, period)
    done = []
    for section in SECTIONS:
        if section.live:
            continue
        row = rows.get(section.key)
        if section.current(row) and not rebuild:
            continue
        row = row or models.AnalyticsReport(
            period_start=period.start, period_end=period.end, kind=section.key
        )
        row.data = section.build(session, period, tz) | {VERSION_KEY: section.version}
        row.built_at = dt.datetime.now(dt.UTC)
        session.add(row)
        done.append(section.key)
    try:
        session.commit()
    except sa_exc.IntegrityError:
        # Another run (the server start and a sync at once) stored it first.
        session.rollback()
        return []
    return done


def due(
    session: sa_orm.Session,
    length: str,
    *,
    now: dt.datetime | None = None,
    tz: dt.tzinfo | None = None,
) -> list[analytics_periods.Period]:
    """The finished periods a report is owed for, oldest first: from the period of the
    first vacancy to the last finished one, at most ``BACKFILL``."""
    first = session.scalar(sa.select(sa.func.min(models.Opportunity.created_at)))
    if first is None:
        return []
    earliest = analytics_periods.containing(length, analytics_periods.local_day(first, tz))
    period = analytics_periods.previous(length, analytics_periods.current(length, now, tz))
    found = []
    while period >= earliest and len(found) < BACKFILL:
        found.append(period)
        period = analytics_periods.previous(length, period)
    return found[::-1]


def build_due(
    session: sa_orm.Session, *, now: dt.datetime | None = None, tz: dt.tzinfo | None = None
) -> list[analytics_periods.Period]:
    """Store every owed report that is missing or was stored by an older version of its
    section. Returns the periods something was stored for."""
    length = analytics_periods.load_length(session)
    return [
        period for period in due(session, length, now=now, tz=tz) if build(session, period, tz=tz)
    ]


def stored_periods(session: sa_orm.Session, length: str) -> list[analytics_periods.Period]:
    """The periods of this length that have a stored report, newest first."""
    pairs = session.execute(
        sa.select(models.AnalyticsReport.period_start, models.AnalyticsReport.period_end)
        .distinct()
        .order_by(models.AnalyticsReport.period_start.desc())
    )
    periods = [analytics_periods.Period(start, end) for start, end in pairs]
    return [period for period in periods if analytics_periods.matches(length, period)]


def load(
    session: sa_orm.Session,
    period: analytics_periods.Period,
    *,
    now: dt.datetime | None = None,
    tz: dt.tzinfo | None = None,
    before: bool = False,
) -> Report:
    """The stored report of a finished period, or a live count when there is none or the
    period is not over. A live section, and a section missing from a stored report or
    stored by an older version of the section, is counted now. ``before`` says the report
    is wanted as the period before of the one shown: the sections that need no period
    before (``self_contained``) are not in it."""
    rows = _rows(session, period) if period.finished(now, tz) else {}
    by_key = {section.key: section for section in SECTIONS}
    rows = {key: row for key, row in rows.items() if key in by_key and by_key[key].current(row)}
    data = {
        section.key: rows[section.key].data
        if section.key in rows
        else section.build(session, period, tz)
        for section in SECTIONS
        if not (before and section.self_contained)
    }
    if not rows:
        return Report(period, data)
    return Report(period, data, built_at=max(row.built_at for row in rows.values()))

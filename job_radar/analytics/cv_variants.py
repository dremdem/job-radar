"""The Which CV gets answers section of the analytics report: applications by the CV that
went out with each, with what came back.

``build`` takes every application sent up to the end of the period (``history.answers``),
leaves out the ones too young to have an answer, and groups the rest by the CV on record
(``Sent.cv``; the ones without a record are a row of their own, never compared). For
each CV it counts the applications, the ones that got any answer and the ones that
reached an interview step; a CV with fewer than ``MIN_APPLICATIONS`` gets no shares.
``reading`` compares the most answered CV with the least answered one and calls it a
difference only from ``MIN_RATIO`` times. The section is a count, not an experiment, and
changes nothing. It is live and counts over all periods up to the chosen one. See
docs/analytics.md#which-cv-gets-answers.

Usage:
    import job_radar.analytics.cv_variants as analytics_cv_variants
"""

import datetime as dt
import typing as t

import sqlalchemy.orm as sa_orm

import job_radar.analytics.applications as analytics_applications
import job_radar.analytics.periods as analytics_periods
import job_radar.analytics.trends as analytics_trends
import job_radar.history.answers as history_answers

# A CV with fewer applications says "not enough data" instead of a share.
MIN_APPLICATIONS = 25
# From how many times one share is called different from another.
MIN_RATIO = 2.0
# An application younger than this many days has not had its time yet.
RIPE_DAYS = analytics_applications.WAITING_DAYS


def _row(name: str | None, outcomes: list[history_answers.Outcome]) -> dict[str, t.Any]:
    answered = sum(1 for outcome in outcomes if outcome.first is not None)
    interview = sum(1 for outcome in outcomes if outcome.interview)
    enough = len(outcomes) >= MIN_APPLICATIONS
    return {
        "cv": name,
        "applications": len(outcomes),
        "answered": answered,
        "interview": interview,
        "answered_share": analytics_trends.share(answered, len(outcomes)) if enough else None,
        "interview_share": analytics_trends.share(interview, len(outcomes)) if enough else None,
        "enough": enough,
    }


def reading(rows: list[dict[str, t.Any]]) -> tuple[bool | None, str]:
    """Whether the CVs with enough data differ in how often they are answered
    (``None``: nothing to compare), and the sentence that says so."""
    enough = [row for row in rows if row["enough"]]
    if len(enough) < 2:
        return None, (
            f"Not enough data to compare: fewer than two CVs have {MIN_APPLICATIONS} "
            "applications old enough to count."
        )
    ranked = sorted(enough, key=lambda row: row["answered"] / row["applications"])
    low, high = ranked[0], ranked[-1]
    shares = f"{high['answered_share']}% against {low['answered_share']}%"
    if high["answered"] == 0:
        return False, "No difference between the CVs: none of them was answered."
    if low["answered"] == 0:
        return True, f"{high['cv']} is answered and {low['cv']} is not: {shares}."
    ratio = (high["answered"] / high["applications"]) / (low["answered"] / low["applications"])
    if ratio < MIN_RATIO:
        return False, (
            "No difference of two times or more between the CVs: "
            f"{high['cv']} {high['answered_share']}%, {low['cv']} {low['answered_share']}%."
        )
    return True, f"{high['cv']} is answered {ratio:.1f} times as often as {low['cv']}: {shares}."


def build(
    session: sa_orm.Session,
    period: analytics_periods.Period,
    tz: dt.tzinfo | None = None,
    now: dt.datetime | None = None,
) -> dict[str, t.Any]:
    """One row per CV on record, the row of the applications without a record, the
    reading and how many applications are behind it, as JSON-ready data."""
    now = now or dt.datetime.now(dt.UTC)
    _, end = period.bounds(tz)
    every = history_answers.outcomes(session, None, end)
    ripe = [one for one in every if (now - one.applied_at).days >= RIPE_DAYS]
    by_name: dict[str, list[history_answers.Outcome]] = {}
    unknown: list[history_answers.Outcome] = []
    for one in ripe:
        if one.sent.cv:
            by_name.setdefault(one.sent.cv, []).append(one)
        else:
            unknown.append(one)
    rows = [_row(name, outcomes) for name, outcomes in by_name.items()]
    rows.sort(key=lambda row: (-row["applications"], row["cv"]))
    differs, text = reading(rows)
    return {
        "sent": len(ripe),
        "young": len(every) - len(ripe),
        # among the young ones too: is the record being kept at all?
        "recorded": sum(1 for one in every if one.sent.cv),
        "rows": rows,
        "unknown": _row(None, unknown),
        "differs": differs,
        "reading": text,
    }

"""The Applications section of the analytics report: what became of the applications
sent in a period.

``build`` takes the applications dated inside the period, known from a confirmation, from
a vacancy marked applied or from both (``history.sent``), and asks ``history.answers``
what each got back: how many were answered, reached an interview step, were rejected or
still wait, how long the first answer took (median and a histogram) and one row per
application for the table. The outcome of an application keeps changing after its period
is over, so the section is live: counted from the data as it is now and never stored.
See docs/analytics.md#applications-of-the-period.

Usage:
    import job_radar.analytics.applications as analytics_applications
"""

import datetime as dt
import statistics
import typing as t

import sqlalchemy.orm as sa_orm

import job_radar.analytics.periods as analytics_periods
import job_radar.history.answers as history_answers

# Days without any answer after which an application counts as waiting too long (#110).
WAITING_DAYS = 10
# (label, last day of the bucket); the last bucket is open.
BUCKETS: list[tuple[str, int | None]] = [
    ("same day", 0),
    ("1-3", 3),
    ("4-7", 7),
    ("8-14", 14),
    ("15-30", 30),
    ("over 30", None),
]


def _bucket(days: int) -> str:
    return next(label for label, last in BUCKETS if last is None or days <= last)


def _row(
    outcome: history_answers.Outcome, now: dt.datetime, tz: dt.tzinfo | None
) -> dict[str, t.Any]:
    sent, first = outcome.sent, outcome.first
    return {
        "company": sent.company.name,
        "opportunity_id": sent.opportunity_id,
        "role": sent.role,
        "known_from": sent.known_from,
        "applied": analytics_periods.local_day(sent.at, tz).isoformat(),
        "first_kind": first.kind if first else None,
        "first_at": analytics_periods.local_day(first.at, tz).isoformat() if first else None,
        "days": outcome.days,
        "date_known": outcome.date_known,
        "interview": outcome.interview,
        "rejected": outcome.rejected,
        "waiting_days": outcome.waiting_days(now),
    }


def build(
    session: sa_orm.Session,
    period: analytics_periods.Period,
    tz: dt.tzinfo | None = None,
    now: dt.datetime | None = None,
) -> dict[str, t.Any]:
    """The counts, the time to the first answer and the rows, as JSON-ready data."""
    now = now or dt.datetime.now(dt.UTC)
    start, end = period.bounds(tz)
    # newest first, as the table shows them
    outcomes = history_answers.outcomes(session, start, end)[::-1]
    rows = [_row(outcome, now, tz) for outcome in outcomes]
    days = [row["days"] for row in rows if row["days"] is not None]
    per_bucket = {label: 0 for label, _ in BUCKETS}
    for value in days:
        per_bucket[_bucket(value)] += 1
    silent = [row for row in rows if row["first_kind"] is None]
    return {
        "sent": len(rows),
        "answered": len(rows) - len(silent),
        "interview": sum(row["interview"] for row in rows),
        "rejected": sum(row["rejected"] for row in rows),
        "silent": len(silent),
        "waiting": sum(row["waiting_days"] > WAITING_DAYS for row in silent),
        "median_days": statistics.median(days) if days else None,
        "timed": len(days),
        "histogram": [[label, per_bucket[label]] for label, _ in BUCKETS],
        "rows": rows,
    }

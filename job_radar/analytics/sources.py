"""The Sources section of the analytics report: which sources are worth their noise.

``build`` takes the vacancies that arrived in a period, gives each to the source that saw
it first (the LinkedIn kinds as one source; an ATS board is where the original was looked
up, never a source of its own) and counts per source how far its vacancies went, by where
they stand now: new, auto-ignored, ignored by hand, interested, applied, answered,
interview, with the average score and the average Claude match. ``repeats`` says how many
vacancies a source only repeated after another one. Telegram is counted per channel too.
Like the Vacancies section it is live: counted from the data as it is now and never
stored. See docs/analytics.md#sources.

Usage:
    import job_radar.analytics.sources as analytics_sources
"""

import collections
import collections.abc as cabc
import datetime as dt
import statistics
import typing as t

import sqlalchemy as sa
import sqlalchemy.orm as sa_orm

import job_radar.analytics.periods as analytics_periods
import job_radar.history.answers as history_answers
import job_radar.history.sent as history_sent
import job_radar.models as models

_TYPE = models.SourceType
_STATE = models.OpportunityState
# source type -> the key of its row; the LinkedIn kinds are one source.
_GROUP: dict[models.SourceType, str] = {
    _TYPE.LINKEDIN_ALERT: "linkedin",
    _TYPE.LINKEDIN_SEARCH: "linkedin",
    _TYPE.LINKEDIN_CAPTURE: "linkedin",
    _TYPE.LINKEDIN_LINK: "linkedin",
}
# Where an original posting was looked up (docs/ats.md): not what found the vacancy.
_ATS = {_TYPE.GREENHOUSE, _TYPE.LEVER, _TYPE.ASHBY, _TYPE.WORKABLE}
ATS = "ats"
# A vacancy with no source record: made from a notice or a confirmation mail.
NONE = "none"
TELEGRAM = _TYPE.TELEGRAM.value
LABELS: dict[str, str] = {
    "linkedin": "LinkedIn",
    "gmail": "Gmail",
    "hh": "hh.ru",
    "himalayas": "Himalayas",
    "remotive": "Remotive",
    "workingnomads": "Working Nomads",
    "weworkremotely": "We Work Remotely",
    "jobicy": "Jobicy",
    "remoteok": "Remote OK",
    "fdetimes": "FDE Times",
    "hackernews": "Hacker News",
    "telegram": "Telegram",
    "manual": "Added by hand",
    ATS: "ATS board only",
    NONE: "No source",
}
# The columns counted from the state of a vacancy: key -> states.
_COUNTS: dict[str, tuple[models.OpportunityState, ...]] = {
    "auto_ignored": (_STATE.AUTO_IGNORE,),
    "to_review": (_STATE.NEW,),
    "ignored": (_STATE.IGNORE,),
    "interested": (_STATE.INTERESTED, _STATE.APPLIED),
    "applied": (_STATE.APPLIED,),
}
# The columns the page shows and sorts by: key -> header.
COLUMNS: dict[str, str] = {
    "new": "New",
    "repeats": "Repeats",
    "auto_ignored": "Auto-ign.",
    "ignored": "Ignored",
    "to_review": "To review",
    "interested": "Interested",
    "applied": "Applied",
    "applied_share": "% of new",
    "answered": "Answered",
    "answered_share": "% of applied",
    "interview": "Interview",
    "score": "Score",
    "match": "Claude %",
}
_JOINED = dt.timedelta(days=history_sent.JOIN_DAYS)


def group(source_type: models.SourceType) -> str:
    """The key of the row a source type is counted in."""
    if source_type in _ATS:
        return ATS
    return _GROUP.get(source_type, source_type.value)


def _first(records: cabc.Iterable[tuple[models.SourceType, dt.datetime, int]]) -> str:
    """The source that saw a vacancy first, from its (type, first seen, id) records. An
    ATS board counts only when there is nothing else."""
    ordered = sorted(records, key=lambda record: (record[0] in _ATS, record[1], record[2]))
    return group(ordered[0][0]) if ordered else NONE


def _share(part: int, whole: int) -> int | None:
    return round(100 * part / whole) if whole else None


def _mean(values: list[float], digits: int) -> float | None:
    """The average, rounded; a whole number with ``digits`` 0."""
    return round(statistics.fmean(values), digits or None) if values else None


class _Row:
    """What one source (or one Telegram channel) brought in the period."""

    def __init__(self, key: str, label: str) -> None:
        self.key, self.label = key, label
        self.states: collections.Counter[models.OpportunityState] = collections.Counter()
        self.repeats = self.answered = self.interview = 0
        self.scores: list[float] = []
        self.matches: list[float] = []

    def as_dict(self) -> dict[str, t.Any]:
        new = sum(self.states.values())
        data: dict[str, t.Any] = {"key": self.key, "label": self.label, "new": new}
        data |= {key: sum(self.states[s] for s in states) for key, states in _COUNTS.items()}
        return data | {
            "repeats": self.repeats,
            "answered": self.answered,
            "interview": self.interview,
            "applied_share": _share(data["applied"], new),
            "answered_share": _share(self.answered, data["applied"]),
            "score": _mean(self.scores, 1),
            "match": _mean(self.matches, 0),
        }


def _matches(session: sa_orm.Session, arrived: tuple) -> dict[int, float]:
    """The match of the latest finished Claude analysis of each vacancy of the period."""
    found: dict[int, float] = {}
    for opportunity_id, result in session.execute(
        sa.select(models.ClaudeAnalysis.opportunity_id, models.ClaudeAnalysis.result)
        .join(models.Opportunity, models.Opportunity.id == models.ClaudeAnalysis.opportunity_id)
        .where(*arrived, models.ClaudeAnalysis.state == "done")
        .order_by(models.ClaudeAnalysis.id)
    ):
        match = (result or {}).get("match")
        if isinstance(match, int | float):
            found[opportunity_id] = match
    return found


def build(
    session: sa_orm.Session, period: analytics_periods.Period, tz: dt.tzinfo | None = None
) -> dict[str, t.Any]:
    """One row per source and one per Telegram channel, as JSON-ready data."""
    start, end = period.bounds(tz)
    arrived = (models.Opportunity.created_at >= start, models.Opportunity.created_at < end)
    vacancies = {
        opportunity_id: (state, score)
        for opportunity_id, state, score in session.execute(
            sa.select(
                models.Opportunity.id, models.Opportunity.state, models.Opportunity.score
            ).where(*arrived)
        )
    }
    # Every record of a vacancy that arrived in the period, or was seen again in it.
    seen = (models.SourceRecord.first_seen_at >= start, models.SourceRecord.first_seen_at < end)
    touched = sa.select(models.SourceRecord.opportunity_id).where(*seen)
    records: dict[int, list[tuple[models.SourceType, dt.datetime, int]]] = collections.defaultdict(
        list
    )
    for opportunity_id, source_type, first_seen_at, record_id in session.execute(
        sa.select(
            models.SourceRecord.opportunity_id,
            models.SourceRecord.source_type,
            models.SourceRecord.first_seen_at,
            models.SourceRecord.id,
        )
        .join(models.Opportunity, models.Opportunity.id == models.SourceRecord.opportunity_id)
        .where(sa.or_(sa.and_(*arrived), models.SourceRecord.opportunity_id.in_(touched)))
    ):
        records[opportunity_id].append((source_type, first_seen_at, record_id))
    first = {opportunity_id: _first(found) for opportunity_id, found in records.items()}

    channel: dict[int, str] = {}
    for opportunity_id, name in session.execute(
        sa.select(models.TelegramPost.opportunity_id, models.TelegramPost.source)
        .join(models.Opportunity, models.Opportunity.id == models.TelegramPost.opportunity_id)
        .where(*arrived)
        .order_by(models.TelegramPost.posted_at.desc(), models.TelegramPost.id.desc())
    ):
        # the earliest post wins: it is the last one written
        channel[opportunity_id] = name

    matches = _matches(session, arrived)
    # A vacancy arrives before you apply to it, but an application joined with its
    # confirmation takes the date of the mail, which can be a few days earlier.
    outcomes = {
        outcome.sent.opportunity.id: outcome
        for outcome in history_answers.outcomes(session, since=start - _JOINED)
        if outcome.sent.opportunity is not None
    }
    rows: dict[str, _Row] = {}
    channels: dict[str, _Row] = {}

    def rows_of(opportunity_id: int) -> list[_Row]:
        key = first.get(opportunity_id, NONE)
        found = [rows.setdefault(key, _Row(key, LABELS.get(key, key)))]
        if key == TELEGRAM and opportunity_id in channel:
            name = channel[opportunity_id]
            found.append(channels.setdefault(name, _Row(name, name)))
        return found

    for opportunity_id, (state, score) in vacancies.items():
        outcome = outcomes.get(opportunity_id)
        for row in rows_of(opportunity_id):
            row.states[state] += 1
            if score is not None:
                row.scores.append(score)
            if opportunity_id in matches:
                row.matches.append(matches[opportunity_id])
            if state is _STATE.APPLIED and outcome is not None:
                row.answered += bool(outcome.answers)
                row.interview += outcome.interview
    # A source repeated a vacancy when it saw it in the period after another source did.
    for opportunity_id, found in records.items():
        again = {
            group(source_type)
            for source_type, first_seen_at, _ in found
            if source_type not in _ATS and start <= _utc(first_seen_at) < end
        } - {first[opportunity_id]}
        for key in again:
            rows.setdefault(key, _Row(key, LABELS.get(key, key))).repeats += 1
    return {
        "rows": [row.as_dict() for row in rows.values()],
        # repeats are counted per source only
        "channels": [row.as_dict() | {"repeats": None} for row in channels.values()],
    }


def _utc(value: dt.datetime) -> dt.datetime:
    # SQLite drops tzinfo; everything stored is UTC.
    return value if value.tzinfo else value.replace(tzinfo=dt.UTC)

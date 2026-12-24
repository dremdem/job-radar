"""The Do the scores predict the answer section of the analytics report: applications by
bands of the numbers the queue is sorted by, with what came back.

``build`` takes every application sent up to the end of the period (``history.answers``),
leaves out the ones too young to have an answer, and groups the rest three ways: by the
rule score of the vacancy, by the match Claude gave it and by Claude's verdict. For each
band it counts the applications, the ones that got any answer and the ones that reached
an interview step; a band with fewer than ``MIN_BAND`` applications gets no shares.
A match is about one CV, so Claude's numbers come from the analysis that read the CV
that went out with the application (``Analyses``). ``reading`` puts the comparison of
the highest and the lowest band into one sentence. The section is advisory: nothing here
changes a score or a prompt. It is live, and it counts over all periods up to the chosen
one, so it needs no period before next to it. See
docs/analytics.md#do-the-scores-predict-the-answer.

Usage:
    import job_radar.analytics.calibration as analytics_calibration
"""

import datetime as dt
import typing as t

import sqlalchemy as sa
import sqlalchemy.orm as sa_orm

import job_radar.analytics.applications as analytics_applications
import job_radar.analytics.periods as analytics_periods
import job_radar.analytics.trends as analytics_trends
import job_radar.history.answers as history_answers
import job_radar.models as models
import job_radar.profile.variants as profile_variants
import job_radar.review.cv as review_cv

# A band with fewer applications says "not enough data" instead of a share.
MIN_BAND = 10
# An application younger than this many days has not had its time yet.
RIPE_DAYS = analytics_applications.WAITING_DAYS
# (key, label, the lowest value of the band), from the lowest band to the highest.
SCORE_BANDS: list[tuple[str, str, float | None]] = [
    ("low", "under 5", None),
    ("mid", "5 to 6.5", 5.0),
    ("good", "6.5 to 8", 6.5),
    ("top", "8 and up", 8.0),
]
MATCH_BANDS: list[tuple[str, str, float | None]] = [
    ("low", "under 40%", None),
    ("mid", "40 to 60%", 40),
    ("good", "60 to 80%", 60),
    ("top", "80% and up", 80),
]
# Claude's verdicts, from the one that speaks against applying to the one for it.
VERDICTS = ("skip", "maybe", "apply")


def _band(value: float, bands: list[tuple[str, str, float | None]]) -> str:
    """The key of the band a value falls into: the highest one it reaches."""
    return next(key for key, _, lowest in reversed(bands) if lowest is None or value >= lowest)


class Analyses(t.NamedTuple):
    """The finished analyses by Claude of the vacancies applied to: per vacancy the
    result of the latest one, and the result of the latest one per CV it read."""

    latest: dict[int, dict[str, t.Any]]
    by_cv: dict[int, dict[str | None, dict[str, t.Any]]]

    def of(self, opportunity_id: int | None, cv: str | None) -> dict[str, t.Any] | None:
        """The result that speaks about an application: the latest analysis that read
        the CV sent; when no CV is on record, the latest one."""
        if opportunity_id is None:
            return None
        if cv is None:
            return self.latest.get(opportunity_id)
        return self.by_cv.get(opportunity_id, {}).get(cv)

    def other_cv(self, opportunity_id: int | None, cv: str | None) -> bool:
        """An analysis is there, and none of them read the CV sent."""
        return self.of(opportunity_id, cv) is None and opportunity_id in self.latest


def _claude(session: sa_orm.Session, opportunity_ids: set[int]) -> Analyses:
    """The finished analyses of these vacancies. A run made before there were several
    CVs has no name stored: it read the default one and counts as such."""
    found = Analyses({}, {})
    if not opportunity_ids:
        return found
    default = profile_variants.default(*review_cv.files(session))
    for analysis in session.scalars(
        sa.select(models.ClaudeAnalysis)
        .where(
            models.ClaudeAnalysis.state == "done",
            models.ClaudeAnalysis.opportunity_id.in_(opportunity_ids),
        )
        .order_by(models.ClaudeAnalysis.id)
    ):
        if not isinstance(analysis.result, dict):
            continue
        found.latest[analysis.opportunity_id] = analysis.result
        name = review_cv.made_with(analysis, default.name if default else None)
        found.by_cv.setdefault(analysis.opportunity_id, {})[name] = analysis.result
    return found


def reading(bands: list[dict[str, t.Any]]) -> tuple[bool | None, str]:
    """Whether the share answered grows from the lowest band with enough data to the
    highest one (``None``: nothing to compare), and the sentence that says so."""
    enough = [band for band in bands if band["enough"]]
    if len(enough) < 2:
        text = f"Not enough data to compare: fewer than two bands have {MIN_BAND} applications."
        return None, text
    low, high = enough[0], enough[-1]
    follows = high["answered_share"] > low["answered_share"]
    how = "more often than" if follows else "no more often than"
    return follows, (
        f"{high['label']} is answered {how} {low['label']}: "
        f"{high['answered_share']}% against {low['answered_share']}%."
    )


def _measure(
    key: str,
    title: str,
    labels: list[tuple[str, str]],
    outcomes: list[tuple[str, history_answers.Outcome]],
) -> dict[str, t.Any]:
    """One table: the outcomes, each with the key of its band, counted per band."""
    bands = []
    for band, label in labels:
        own = [outcome for one, outcome in outcomes if one == band]
        answered = sum(1 for outcome in own if outcome.first is not None)
        interview = sum(1 for outcome in own if outcome.interview)
        enough = len(own) >= MIN_BAND
        bands.append(
            {
                "key": band,
                "label": label,
                "applications": len(own),
                "answered": answered,
                "interview": interview,
                "answered_share": analytics_trends.share(answered, len(own)) if enough else None,
                "interview_share": analytics_trends.share(interview, len(own)) if enough else None,
                "enough": enough,
            }
        )
    follows, text = reading(bands)
    return {
        "key": key,
        "title": title,
        "covered": len(outcomes),
        "bands": bands,
        "follows": follows,
        "reading": text,
    }


def build(
    session: sa_orm.Session,
    period: analytics_periods.Period,
    tz: dt.tzinfo | None = None,
    now: dt.datetime | None = None,
) -> dict[str, t.Any]:
    """The three tables with their bands and readings, and how many applications are
    behind them, as JSON-ready data."""
    now = now or dt.datetime.now(dt.UTC)
    _, end = period.bounds(tz)
    every = history_answers.outcomes(session, None, end)
    ripe = [one for one in every if (now - one.applied_at).days >= RIPE_DAYS]
    ids = {one.sent.opportunity_id for one in ripe if one.sent.opportunity_id is not None}
    scores = dict(
        session.execute(
            sa.select(models.Opportunity.id, models.Opportunity.score).where(
                models.Opportunity.id.in_(ids), models.Opportunity.score.is_not(None)
            )
        ).all()
    )
    claude = _claude(session, ids)
    by_score, by_match, by_verdict = [], [], []
    other_cv = 0
    for one in ripe:
        opportunity_id = one.sent.opportunity_id
        if opportunity_id in scores:
            by_score.append((_band(scores[opportunity_id], SCORE_BANDS), one))
        result = claude.of(opportunity_id, one.sent.cv)
        if result is None:
            other_cv += claude.other_cv(opportunity_id, one.sent.cv)
            continue
        match, verdict = result.get("match"), result.get("verdict")
        if isinstance(match, int | float):
            by_match.append((_band(match, MATCH_BANDS), one))
        if verdict in VERDICTS:
            by_verdict.append((verdict, one))
    return {
        "sent": len(ripe),
        "young": len(every) - len(ripe),
        # analysed, but with another CV than the one that went out
        "other_cv": other_cv,
        "measures": [
            _measure(
                "score", "Rule score", [(key, label) for key, label, _ in SCORE_BANDS], by_score
            ),
            _measure(
                "match", "Claude's match", [(key, label) for key, label, _ in MATCH_BANDS], by_match
            ),
            _measure("verdict", "Claude's verdict", [(key, key) for key in VERDICTS], by_verdict),
        ],
    }

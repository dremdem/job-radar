"""The conclusion Claude writes on what to learn, once per finished period.

``facts`` puts together what Claude gets: the numbers of the period (the ranking of
``analytics.learning`` with its parts, the rising and falling technologies, the roles of
the titles, the best three) and the lists of the profile. No vacancy text, title or
company is in it. ``write`` asks Claude for the period that just ended, when nothing is
stored for it yet: 3 to 5 recommendations with the reason, the size of the step and what
in the CV backs it up. Only technologies of the ranking are kept. The answer is stored
as a row of ``analytics_reports`` with the kind ``advice``, next to the model, the
version of the prompt and the cost; a failure is stored too and tried again at the next
call, ``ATTEMPTS`` times in all. ``load`` reads the stored row for the page. The caller
(the Analytics step of a sync) decides whether Claude may be asked at all. See
docs/analytics.md#the-conclusion-by-claude.

Usage:
    import job_radar.analytics.advice as analytics_advice
"""

import dataclasses
import datetime as dt
import json
import typing as t

import sqlalchemy as sa
import sqlalchemy.orm as sa_orm

import job_radar.ai.claude.runner as claude_runner
import job_radar.analytics.learning as analytics_learning
import job_radar.analytics.periods as analytics_periods
import job_radar.analytics.technologies as analytics_technologies
import job_radar.analytics.titles as analytics_titles
import job_radar.models as models
import job_radar.profile.home as profile_home
import job_radar.profile.skills as profile_skills
import job_radar.profile.stack as profile_stack

# The ``kind`` of the stored rows.
KIND = "advice"
# Raised when the prompt or what Claude gets changes; stored with every conclusion.
PROMPT_VERSION = "1"
# How many times a failed conclusion is tried in all, one try per call.
ATTEMPTS = 3
# The states of a stored row, and of an ``Outcome``.
DONE = "done"
FAILED = "failed"
# nothing was due, or there was nothing to rank
NOTHING = "nothing"
# the subscription's limit: no attempt was spent
WAITING = "waiting"
# The sizes of a step Claude may name.
STEPS = ("days", "weeks", "months")
# How many recommendations are kept, and how many roles Claude is told about.
RECOMMENDATIONS = 5
ROLES = 6

_TEXT = {"type": "string"}
SCHEMA: dict[str, t.Any] = {
    "type": "object",
    "properties": {
        "summary": _TEXT,
        "recommendations": {
            "type": "array",
            "minItems": 1,
            "maxItems": RECOMMENDATIONS,
            "items": {
                "type": "object",
                "properties": {
                    "technology": _TEXT,
                    "why": _TEXT,
                    "step": {"type": "string", "enum": list(STEPS)},
                    "cv": _TEXT,
                },
                "required": ["technology", "why", "step", "cv"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["summary", "recommendations"],
    "additionalProperties": False,
}

_TASK = """# The task

Write the conclusion of this period: what is best to learn right now.

- "summary": two or three sentences on what the numbers of the period say.
- "recommendations": 3 to 5 technologies, the most worth learning first (fewer when the
  ranking has fewer). "technology" is the name of a row of "ranking", copied exactly;
  recommend nothing that is not in the ranking.
- "why": one or two sentences with the numbers that speak for it (its share, what it
  would unlock, its trend, what goes with it). Use only the numbers given above.
- "step": how long it takes this candidate to get useful at it: "days", "weeks" or
  "months". Judge from the CV and the profile: what is close to known things is a
  smaller step.
- "cv": what in the CV it would back up or extend, in one sentence; an empty string when
  nothing in the CV relates to it.

The ranking is a formula, not a verdict: you may put a technology with fewer points
first when the CV makes it the better step, and say why. A blocker in the profile is
something the candidate chose not to learn: recommend it only when the numbers are hard
to ignore, and say so."""


@dataclasses.dataclass(frozen=True)
class Outcome:
    """What one call of ``write`` came to, for the log of the sync."""

    # ``None``: no period was due
    period: analytics_periods.Period | None
    # done / failed / nothing / waiting
    state: str
    detail: str = ""


def system_prompt(language: str) -> str:
    return (
        "You advise a software developer on what to learn next, from statistics of the job "
        "vacancies their search brought in one period. Judge only from the numbers, the "
        "profile and the CV you are given; never invent a number, a trend or a fact about "
        "the market or the candidate. The numbers describe this candidate's own sources "
        f"and searches, not the whole market. Write in {language}; keep the names of "
        "technologies as they are."
    )


def facts(
    session: sa_orm.Session,
    period: analytics_periods.Period,
    tz: dt.tzinfo | None = None,
    *,
    profile: profile_stack.Profile | None = None,
) -> dict[str, t.Any] | None:
    """The numbers of the period Claude gets, JSON-ready; ``None`` when the period has
    nothing to rank. ``profile`` is the profile file of the settings when not given."""
    profile = profile if profile is not None else profile_home.current_profile()
    given = profile or profile_stack.Profile()
    learning = analytics_learning.build(session, period, tz, profile=given)
    if not learning["rows"]:
        return None
    demand = analytics_technologies.build(session, period, tz, profile=given)
    titles = analytics_titles.build(session, period, tz)

    def trend(row: dict[str, t.Any]) -> str:
        return "rising" if row["rising"] else "falling" if row["falling"] else "steady"

    return {
        "period": period.label,
        "vacancies_arrived": demand["arrived"],
        "vacancies_with_description": learning["total"],
        "roles": [
            {"role": role["label"], "share_percent": role["share"]}
            for role in titles["roles"][:ROLES]
        ],
        "ranking": [
            {
                "technology": row["name"],
                "category": profile_skills.CATEGORIES[row["category"]],
                "points": row["points"],
                "share_percent": row["share"],
                "vacancies": row["count"],
                "required_in": row["required"],
                "would_unlock": row["unlock"],
                "trend": trend(row),
                "in_profile": "not listed" if row["level"] == "unknown" else row["level"],
            }
            for row in learning["rows"]
        ],
        "rising": [row["name"] for row in demand["rising"]],
        "falling": [row["name"] for row in demand["falling"]],
        "new_in_top": demand["new_in_top"],
        "named_together": [f"{pair['a']} + {pair['b']}" for pair in demand["pairs"]],
        "best_three": learning["best"],
        "best_three_unlock": learning["best_unlocks"],
        "profile": {
            "known": list(given.known),
            "learnable": list(given.learnable),
            "blockers": list(given.blockers),
        },
    }


def prompt(numbers: dict[str, t.Any], cv: str | None, before: list[str]) -> str:
    """The message for Claude: the numbers, what was recommended before, the CV, the task."""
    parts = [
        "# The numbers of the period\n\n"
        "points = (share + 2 x would unlock) x trend x level; shares are in % of the "
        'vacancies with a description. "would_unlock" counts the vacancies within reach '
        "that require nothing else the profile lacks.\n\n"
        f"```json\n{json.dumps(numbers, ensure_ascii=False, indent=1)}\n```"
    ]
    if before:
        parts.append(f"Recommended in the period before: {', '.join(before)}")
    parts.append(
        "# The CV\n\n"
        + (cv.strip() if cv and cv.strip() else 'No CV is configured: leave "cv" empty.')
    )
    parts.append(_TASK)
    return "\n\n".join(parts)


def load(
    session: sa_orm.Session, period: analytics_periods.Period
) -> models.AnalyticsReport | None:
    """The stored conclusion of a period, done or failed; ``None`` when none was tried."""
    return session.scalar(
        sa.select(models.AnalyticsReport).where(
            models.AnalyticsReport.period_start == period.start,
            models.AnalyticsReport.period_end == period.end,
            models.AnalyticsReport.kind == KIND,
        )
    )


def recommended(row: models.AnalyticsReport | None) -> list[str]:
    """The technologies a stored conclusion recommends, in its order."""
    if row is None or row.data.get("state") != DONE:
        return []
    return [str(item.get("technology")) for item in row.data.get("recommendations") or []]


def due(
    session: sa_orm.Session, *, now: dt.datetime | None = None, tz: dt.tzinfo | None = None
) -> analytics_periods.Period | None:
    """The period that just ended, when its conclusion is not written yet and has tries
    left; ``None`` otherwise. Earlier periods are never due."""
    length = analytics_periods.load_length(session)
    period = analytics_periods.previous(length, analytics_periods.current(length, now, tz))
    row = load(session, period)
    if row is not None and (
        row.data.get("state") == DONE or row.data.get("attempts", 0) >= ATTEMPTS
    ):
        return None
    return period


def _checked(structured: t.Any, ranked: list[str]) -> dict[str, t.Any]:
    """The answer with only what can be kept: recommendations that name a technology of
    the ranking, each once, called as the ranking calls it."""
    if not isinstance(structured, dict):
        raise claude_runner.ClaudeError("the answer has no structured result", transient=True)
    names = {name.casefold(): name for name in ranked}
    kept: list[dict[str, str]] = []
    for item in structured.get("recommendations") or []:
        if not isinstance(item, dict):
            continue
        name = names.get(str(item.get("technology") or "").strip().casefold())
        step = str(item.get("step") or "")
        if name is None or step not in STEPS or name in {one["technology"] for one in kept}:
            continue
        kept.append(
            {
                "technology": name,
                "why": str(item.get("why") or "").strip(),
                "step": step,
                "cv": str(item.get("cv") or "").strip(),
            }
        )
    if not kept:
        raise claude_runner.ClaudeError("no recommendation names a technology of the ranking")
    return {
        "summary": str(structured.get("summary") or "").strip(),
        "recommendations": kept[:RECOMMENDATIONS],
    }


def write(
    session: sa_orm.Session,
    runner: claude_runner.Runner,
    *,
    cv: str | None,
    model: str,
    language: str,
    now: dt.datetime | None = None,
    tz: dt.tzinfo | None = None,
    profile: profile_stack.Profile | None = None,
) -> Outcome:
    """Ask Claude for the conclusion of the period that just ended and store the answer,
    or the failure. One try per call; nothing is asked when nothing is due or the period
    has nothing to rank."""
    period = due(session, now=now, tz=tz)
    if period is None:
        return Outcome(None, NOTHING)
    numbers = facts(session, period, tz, profile=profile)
    if numbers is None:
        return Outcome(period, NOTHING, "nothing to rank")
    length = analytics_periods.load_length(session)
    before = recommended(load(session, analytics_periods.previous(length, period)))
    row = load(session, period) or models.AnalyticsReport(
        period_start=period.start, period_end=period.end, kind=KIND, data={}
    )
    attempts = row.data.get("attempts", 0) + 1
    try:
        reply = runner.run(
            prompt(numbers, cv, before),
            system=system_prompt(language),
            model=model,
            schema=SCHEMA,
        )
        result = _checked(reply.structured, [one["technology"] for one in numbers["ranking"]])
    except Exception as error:
        detail = str(error) or error.__class__.__name__
        if claude_runner.is_usage_limit(detail):
            return Outcome(period, WAITING, detail)
        row.data = {"state": FAILED, "error": detail, "attempts": attempts}
        row.built_at = dt.datetime.now(dt.UTC)
        session.add(row)
        session.commit()
        return Outcome(period, FAILED, detail)
    row.data = result | {
        "state": DONE,
        "model": model,
        "language": language,
        "prompt_version": PROMPT_VERSION,
        "cost_usd": reply.cost_usd,
        "attempts": attempts,
    }
    row.built_at = dt.datetime.now(dt.UTC)
    session.add(row)
    session.commit()
    return Outcome(period, DONE)

"""The advice Claude writes on the CV: what to reword, add, move or shorten, against the
vacancies of a period.

``facts`` puts together what Claude gets next to the CV: the numbers of the period (the
roles, the technologies asked most with whether the CV names them, the lists of
``analytics.cv``, what Claude's analyses of the period said), what the check of the CV
found and the lists of the profile. No vacancy text, title or company is in it. ``write``
asks for the period that just ended when nothing is stored for it yet, or for any period
on demand, and keeps only the changes whose quote stands in the CV (``quoted``; for an
``add``, in the CV or in the known list of the profile): Claude may not bring its own
facts. The answer is stored as a row of ``analytics_reports`` with the kind
``cv_advice``, next to the version of the CV, the model, the version of the prompt and
the cost; a failure is stored too and tried again at the next call, ``ATTEMPTS`` times
in all. An advice written while its period is still running is ``partial`` and is
written again once the period is over. With several CVs the advice written by itself is
for the default one; one asked for another CV is a row of its own (``kind_of``), and
every row names the CV it was written for. ``load`` reads the stored row of a period,
``latest`` the newest written one. See docs/analytics.md#the-advice-by-claude.

Usage:
    import job_radar.analytics.cv_advice as analytics_cv_advice
"""

import collections
import datetime as dt
import hashlib
import json
import re
import typing as t

import sqlalchemy as sa
import sqlalchemy.orm as sa_orm

import job_radar.ai.claude.runner as claude_runner
import job_radar.analytics.advice as analytics_advice
import job_radar.analytics.cv as analytics_cv
import job_radar.analytics.periods as analytics_periods
import job_radar.analytics.technologies as analytics_technologies
import job_radar.analytics.titles as analytics_titles
import job_radar.models as models
import job_radar.profile.cv as profile_cv
import job_radar.profile.home as profile_home
import job_radar.profile.skills as profile_skills
import job_radar.profile.stack as profile_stack

# The ``kind`` of the stored rows.
KIND = "cv_advice"
# Raised when the prompt or what Claude gets changes; stored with every advice.
PROMPT_VERSION = "1"
# How many times a failed advice is tried in all, one try per call.
ATTEMPTS = 3
# The states of a stored row and of an ``Outcome``, as for the conclusion on what to learn.
DONE = analytics_advice.DONE
FAILED = analytics_advice.FAILED
NOTHING = analytics_advice.NOTHING
WAITING = analytics_advice.WAITING
# What a change may be.
KINDS = ("reword", "add", "reorder", "shorten")
ADD = "add"
# How many changes are kept, and how much of the period Claude is told about.
CHANGES = 8
ROLES = 6
TECHNOLOGIES = 20
GAPS = 10
# A quote shorter than this proves nothing.
QUOTE_MIN = 3
VERDICTS = ("apply", "maybe", "skip")

# The parts of a change.
SCHEMA_KEYS = ("kind", "where", "quote", "advice", "reason")

_TEXT = {"type": "string"}
SCHEMA: dict[str, t.Any] = {
    "type": "object",
    "properties": {
        "summary": _TEXT,
        "changes": {
            "type": "array",
            "minItems": 1,
            "maxItems": CHANGES,
            "items": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": list(KINDS)},
                    "where": _TEXT,
                    "quote": _TEXT,
                    "advice": _TEXT,
                    "reason": _TEXT,
                },
                "required": ["kind", "where", "quote", "advice", "reason"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["summary", "changes"],
    "additionalProperties": False,
}

_TASK = """# The task

Say what to change in this CV so that it answers what the vacancies of the period ask
for. Use only facts the CV and the profile already state: never add a skill, a number,
a title, a date or a result that neither of them has. When the vacancies ask for
something the candidate does not have, it is not a change to the CV: leave it out.

- "summary": two or three sentences on how the CV stands against the numbers.
- "changes": up to 8 changes, the one that matters most first. Each has:
  - "kind": "reword" (say a line in the words the vacancies use), "add" (something true
    the CV does not say), "reorder" (move up what the period asks for more), "shorten"
    (what takes more room than the period gives it).
  - "where": the heading of the CV the change belongs under.
  - "quote": the text of the CV the change is about, copied exactly, one line or a part
    of one, without "...". For "add": the text of the CV that proves the fact, copied
    exactly, or the entry of the profile's "known" list that does.
  - "advice": what to do; for "reword" the new wording, which may only rearrange and
    rename what the quoted line already says.
  - "reason": why, with the numbers above it rests on. Use only the numbers given.

A change whose quote is not in the CV or the known list is thrown away, so quote before
you advise. What "cv_check" already found may be used, not repeated as it is."""


def system_prompt(language: str) -> str:
    return (
        "You review a software developer's CV against statistics of the job vacancies "
        "their search brought in one period. Judge only from the CV, the profile and the "
        "numbers you are given; never invent a fact about the candidate, a number or a "
        "trend. The numbers describe this candidate's own sources and searches, not the "
        f"whole market. Write in {language}; keep the names of technologies as they are, "
        "and quote the CV in the CV's own words."
    )


def _plain(text: str) -> str:
    """A text as it reads: without Markdown marks, with single spaces, in one case."""
    text = re.sub(r"(?m)^\s*(?:#{1,6}|[-+]|\u2022)\s+", "", text)
    text = re.sub(r"[*`]", "", text)
    return re.sub(r"\s+", " ", text).strip().casefold()


def quoted(quote: str, text: str) -> bool:
    """Whether a quote stands in a text, whatever its Markdown marks, line breaks and
    case. A quote under ``QUOTE_MIN`` characters is no quote."""
    plain = _plain(quote)
    return len(plain) >= QUOTE_MIN and plain in _plain(text)


def facts(
    session: sa_orm.Session,
    period: analytics_periods.Period,
    tz: dt.tzinfo | None = None,
    *,
    cv: profile_cv.Cv,
    profile: profile_stack.Profile | None = None,
) -> dict[str, t.Any] | None:
    """What Claude gets next to the CV, JSON-ready; ``None`` when no vacancy of the
    period has a description to compare the CV with. ``profile`` is the profile file of
    the settings when not given."""
    profile = profile if profile is not None else profile_home.current_profile()
    given = profile or profile_stack.Profile()
    against = analytics_cv.build(session, period, tz, profile=given, cv=cv)
    if not against["total"]:
        return None
    demand = analytics_technologies.build(session, period, tz, profile=given)
    titles = analytics_titles.build(session, period, tz)
    in_cv = {skill.name for skill in profile_skills.mentioned(cv.text)}
    results = analytics_cv.analyses(session, *period.bounds(tz))
    verdicts = collections.Counter(str(result.get("verdict")) for result in results)
    matches = [
        result["match"] for result in results if isinstance(result.get("match"), (int, float))
    ]

    def gaps(result: dict[str, t.Any], needed: str | None = None) -> list[str]:
        return [
            str(gap.get("skill") or "")
            for gap in result.get("gaps") or []
            if isinstance(gap, dict) and needed in (None, gap.get("requirement"))
        ]

    named = analytics_cv.named(results, gaps)
    must = analytics_cv.named(results, lambda result: gaps(result, "must_have"))

    def trend(row: dict[str, t.Any]) -> str:
        return "rising" if row["rising"] else "falling" if row["falling"] else "steady"

    def level(row: dict[str, t.Any]) -> str:
        return "not listed" if row["level"] == profile_stack.UNKNOWN else row["level"]

    asked = [row for row in demand["rows"] if row["technology"]][:TECHNOLOGIES]
    coverage = against["coverage"]
    return {
        "period": period.label,
        "vacancies_arrived": demand["arrived"],
        "vacancies_with_description": against["total"],
        "roles": [
            {"role": role["label"], "share_percent": role["share"]}
            for role in titles["roles"][:ROLES]
        ],
        "technologies_asked_most": [
            {
                "technology": row["name"],
                "share_percent": row["share"],
                "required_in": row["required"],
                "trend": trend(row),
                "in_cv": row["name"] in in_cv,
                "in_profile": level(row),
            }
            for row in asked
        ],
        "cv_names_of_the_most_asked": f"{coverage['named']} of {coverage['of']}",
        "known_but_not_in_cv": [
            {"name": row["name"], "share_percent": row["share"]} for row in against["easy"]
        ],
        "asked_not_known_not_in_cv": [
            {"technology": row["name"], "share_percent": row["share"], "in_profile": level(row)}
            for row in against["lacking"]
        ],
        "practices_and_soft_skills_not_in_cv": [
            {"name": row["name"], "share_percent": row["share"]} for row in against["other"]
        ],
        "in_cv_hardly_asked": [
            {"technology": row["name"], "share_percent": row["share"]} for row in against["rare"]
        ],
        "analyses_of_the_period": {
            "vacancies_analysed": len(results),
            "verdicts": {verdict: verdicts[verdict] for verdict in VERDICTS},
            "average_match_percent": round(sum(matches) / len(matches)) if matches else None,
            "gaps_named_most": [
                {"skill": skill, "vacancies": count, "must_have_in": must[skill]}
                for skill, count in sorted(
                    named.items(), key=lambda item: (-item[1], item[0].casefold())
                )[:GAPS]
            ],
            "keywords_not_in_cv": [
                {"keyword": row["keyword"], "vacancies": row["count"]}
                for row in against["keywords"]
            ],
        },
        "cv_check": [
            {"rule": finding.title, "fine": finding.ok, "finding": finding.text}
            for finding in profile_cv.check(cv.text)
        ],
        "profile": {
            "known": list(given.known),
            "learnable": list(given.learnable),
            "blockers": list(given.blockers),
        },
    }


def prompt(numbers: dict[str, t.Any], cv: str) -> str:
    """The message for Claude: the numbers, the CV, the task."""
    return "\n\n".join(
        [
            "# The numbers of the period\n\n"
            'Shares are in % of the vacancies with a description. "in_cv" says whether '
            'the text of the CV names the technology; "cv_check" is what a mechanical '
            "check of the CV found.\n\n"
            f"```json\n{json.dumps(numbers, ensure_ascii=False, indent=1)}\n```",
            "# The CV\n\n" + cv.strip(),
            _TASK,
        ]
    )


def kind_of(other: str | None = None) -> str:
    """The ``kind`` of the stored rows of a CV: ``cv_advice`` for the default one
    (``None``), and for another one that with a short hash of its name, which fits the
    column whatever the file is called. The name itself is in the row."""
    if other is None:
        return KIND
    return f"{KIND}:{hashlib.sha256(other.encode()).hexdigest()[:12]}"


def load(
    session: sa_orm.Session, period: analytics_periods.Period, other: str | None = None
) -> models.AnalyticsReport | None:
    """The stored advice of a period, done or failed; ``None`` when none was tried.
    ``other``: the name of a CV that is not the default one, for the advice asked for
    it."""
    return session.scalar(
        sa.select(models.AnalyticsReport).where(
            models.AnalyticsReport.period_start == period.start,
            models.AnalyticsReport.period_end == period.end,
            models.AnalyticsReport.kind == kind_of(other),
        )
    )


def latest(session: sa_orm.Session) -> models.AnalyticsReport | None:
    """The written advice of the newest period; ``None`` when none was written."""
    rows = session.scalars(
        sa.select(models.AnalyticsReport)
        .where(models.AnalyticsReport.kind == KIND)
        .order_by(models.AnalyticsReport.period_start.desc())
    )
    return next((row for row in rows if row.data.get("state") == DONE), None)


def due(
    session: sa_orm.Session, *, now: dt.datetime | None = None, tz: dt.tzinfo | None = None
) -> analytics_periods.Period | None:
    """The period that just ended, when its advice is not written yet (or was written
    before the period was over) and has tries left; ``None`` otherwise."""
    length = analytics_periods.load_length(session)
    period = analytics_periods.previous(length, analytics_periods.current(length, now, tz))
    row = load(session, period)
    if row is None or row.data.get("partial"):
        return period
    if row.data.get("state") == DONE or row.data.get("attempts", 0) >= ATTEMPTS:
        return None
    return period


def _checked(structured: t.Any, cv: str, known: list[str]) -> dict[str, t.Any]:
    """The answer with only what can be kept: changes of a known kind whose quote stands
    in the CV, or, for an ``add``, names an entry of the profile's known list."""
    if not isinstance(structured, dict):
        raise claude_runner.ClaudeError("the answer has no structured result", transient=True)
    listed = {name.casefold() for name in known}
    kept: list[dict[str, str]] = []
    dropped = 0
    for item in structured.get("changes") or []:
        if not isinstance(item, dict):
            continue
        change = {key: str(item.get(key) or "").strip() for key in SCHEMA_KEYS}
        backed = quoted(change["quote"], cv) or (
            change["kind"] == ADD and change["quote"].casefold() in listed
        )
        if change["kind"] in KINDS and backed and change["advice"]:
            kept.append(change)
        else:
            dropped += 1
    if not kept:
        raise claude_runner.ClaudeError("no change quotes the CV or the known list")
    return {
        "summary": str(structured.get("summary") or "").strip(),
        "changes": kept[:CHANGES],
        "dropped": dropped,
    }


def write(
    session: sa_orm.Session,
    runner: claude_runner.Runner,
    *,
    cv: profile_cv.Cv | None,
    model: str,
    language: str,
    now: dt.datetime | None = None,
    tz: dt.tzinfo | None = None,
    profile: profile_stack.Profile | None = None,
    period: analytics_periods.Period | None = None,
    variant: str | None = None,
    other: bool = False,
) -> analytics_advice.Outcome:
    """Ask Claude for the advice on the CV and store the answer, or the failure. Without
    ``period``: for the period that just ended, one try per call, and nothing is asked
    when nothing is due. With one (on demand): for that period, whatever is stored; a
    failure then leaves a written advice as it was. Nothing is asked without a CV or
    when the period has no description to compare it with. ``variant`` is the name of
    the CV, stored with the answer; ``other`` says it is not the default one, so the
    answer is stored apart from the default one's (on demand only)."""
    on_demand = period is not None
    period = period or due(session, now=now, tz=tz)
    if period is None:
        return analytics_advice.Outcome(None, NOTHING)
    if cv is None:
        return analytics_advice.Outcome(period, NOTHING, "no CV")
    profile = profile if profile is not None else profile_home.current_profile()
    numbers = facts(session, period, tz, cv=cv, profile=profile)
    if numbers is None:
        return analytics_advice.Outcome(period, NOTHING, "nothing to compare the CV with")
    length = analytics_periods.load_length(session)
    partial = period == analytics_periods.current(length, now, tz)
    apart = variant if other and on_demand else None
    row = load(session, period, apart) or models.AnalyticsReport(
        period_start=period.start, period_end=period.end, kind=kind_of(apart), data={}
    )
    written = row.data.get("state") == DONE
    attempts = 1 if on_demand or written else row.data.get("attempts", 0) + 1
    try:
        reply = runner.run(
            prompt(numbers, cv.text),
            system=system_prompt(language),
            model=model,
            schema=SCHEMA,
        )
        result = _checked(reply.structured, cv.text, (profile or profile_stack.Profile()).known)
    except Exception as error:
        detail = str(error) or error.__class__.__name__
        if claude_runner.is_usage_limit(detail):
            return analytics_advice.Outcome(period, WAITING, detail)
        if not (on_demand and written):
            row.data = {
                "state": FAILED,
                "error": detail,
                "attempts": attempts,
                "cv_variant": variant,
            }
            row.built_at = dt.datetime.now(dt.UTC)
            session.add(row)
            session.commit()
        return analytics_advice.Outcome(period, FAILED, detail)
    row.data = result | {
        "state": DONE,
        "cv_digest": cv.digest,
        "cv_variant": variant,
        "partial": partial,
        "model": model,
        "language": language,
        "prompt_version": PROMPT_VERSION,
        "cost_usd": reply.cost_usd,
        "attempts": attempts,
    }
    row.built_at = dt.datetime.now(dt.UTC)
    session.add(row)
    session.commit()
    return analytics_advice.Outcome(period, DONE)

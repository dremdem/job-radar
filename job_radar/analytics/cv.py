"""The Your CV against the market section of the analytics report: what the vacancies of
a period ask for, looked up in the text of the CV.

``build`` takes what ``analytics.technologies`` counts for the period and the CV as it
is now (``profile.cv``), and returns: how many of the ``TOP`` most asked technologies the
CV names; what is asked and not named, split into what the profile calls known (the easy
fix), the technologies it does not, and the practices, soft skills and domains; the
``cv_keywords`` of Claude's analyses of the period's vacancies that the CV lacks
(``analyses`` reads them, ``keywords`` counts them); and the technologies the CV names
that the period hardly asks for. A
blocker of the profile is never listed as missing. No model is asked. The section is
live and compares nothing with the period before: the CV is read as it is now. See
docs/analytics.md#your-cv-against-the-market.

Usage:
    import job_radar.analytics.cv as analytics_cv
"""

import collections
import collections.abc as cabc
import datetime as dt
import typing as t

import sqlalchemy as sa
import sqlalchemy.orm as sa_orm

import job_radar.analytics.periods as analytics_periods
import job_radar.analytics.technologies as analytics_technologies
import job_radar.analytics.trends as analytics_trends
import job_radar.models as models
import job_radar.profile.cv as profile_cv
import job_radar.profile.home as profile_home
import job_radar.profile.skills as profile_skills
import job_radar.profile.stack as profile_stack
import job_radar.profile.variants as profile_variants

# The coverage looks at this many of the most asked technologies.
TOP = 20
# How many rows a list has, and how many vacancies an entry needs to be on one.
LISTED = 10
MIN = analytics_trends.MIN
# How many of Claude's keywords are listed, and how many vacancies one needs.
KEYWORDS = 15
KEYWORD_MIN = 2
# A technology the CV names is hardly asked under this share, in percent.
RARE_SHARE = 2.0
KNOWN = "known"
BLOCKER = "blocker"

# Reads the names of one analysis result.
Read = cabc.Callable[[dict[str, t.Any]], cabc.Iterable[t.Any]]


def analyses(
    session: sa_orm.Session, start: dt.datetime, end: dt.datetime
) -> list[dict[str, t.Any]]:
    """The results of Claude's finished analyses of the vacancies that arrived from
    ``start`` to ``end``, one per vacancy: the latest one speaks for it."""
    latest: dict[int, dict[str, t.Any]] = {}
    for opportunity_id, result in session.execute(
        sa.select(models.ClaudeAnalysis.opportunity_id, models.ClaudeAnalysis.result)
        .join(models.Opportunity, models.Opportunity.id == models.ClaudeAnalysis.opportunity_id)
        .where(
            models.ClaudeAnalysis.state == "done",
            models.Opportunity.created_at >= start,
            models.Opportunity.created_at < end,
        )
        .order_by(models.ClaudeAnalysis.id)
    ):
        latest[opportunity_id] = result if isinstance(result, dict) else {}
    return list(latest.values())


def named(results: list[dict[str, t.Any]], read: Read) -> collections.Counter[str]:
    """In how many analyses each name stands, ``read`` giving the names of one. A name
    the dictionary has goes under the name of its entry, another one as it was written
    most often."""
    counts: collections.Counter[str] = collections.Counter()
    spelled: dict[str, collections.Counter[str]] = collections.defaultdict(collections.Counter)
    for result in results:
        keys = set()
        for name in read(result):
            name = str(name).strip()
            if not name:
                continue
            skill = profile_skills.by_name(name)
            key = skill.name.casefold() if skill else name.casefold()
            spelled[key][skill.name if skill else name] += 1
            keys.add(key)
        counts.update(keys)
    return collections.Counter(
        {spelled[key].most_common(1)[0][0]: count for key, count in counts.items()}
    )


def keywords(results: list[dict[str, t.Any]]) -> collections.Counter[str]:
    """In how many analyses each of the ``cv_keywords`` stands."""
    return named(results, lambda result: result.get("cv_keywords") or [])


def build(
    session: sa_orm.Session,
    period: analytics_periods.Period,
    tz: dt.tzinfo | None = None,
    *,
    profile: profile_stack.Profile | None = None,
    cv: profile_cv.Cv | None = None,
) -> dict[str, t.Any]:
    """The CV against the vacancies of the period, as JSON-ready data. ``profile`` and
    ``cv`` are the files of the settings when they are not given (of several CVs the
    default one); without a CV the
    answer only says so."""
    cv = cv if cv is not None else profile_variants.in_effect(session)
    if cv is None:
        return {"cv": False}
    profile = profile if profile is not None else profile_home.current_profile()
    demand = analytics_technologies.build(
        session, period, tz, profile=profile or profile_stack.Profile()
    )
    in_cv = {skill.name for skill in profile_skills.mentioned(cv.text)}
    asked = {row["name"]: row for row in demand["rows"]}
    technologies = [row for row in demand["rows"] if row["technology"]]

    def listed(row: dict[str, t.Any]) -> dict[str, t.Any]:
        keys = ("name", "category", "count", "share", "required", "level", "rising")
        return {key: row[key] for key in keys}

    # the rows come the most asked first
    missing = [row for row in demand["rows"] if row["name"] not in in_cv and row["count"] >= MIN]
    easy = [listed(row) for row in missing if row["level"] == KNOWN]
    lacking = [
        listed(row) for row in missing if row["technology"] and row["level"] not in (KNOWN, BLOCKER)
    ]
    other = [listed(row) for row in missing if not row["technology"] and row["level"] != KNOWN]
    blockers = sum(1 for row in missing if row["technology"] and row["level"] == BLOCKER)

    results = analyses(session, *period.bounds(tz))
    analysed = len(results)
    frequent = [
        (keyword, count) for keyword, count in keywords(results).items() if count >= KEYWORD_MIN
    ]
    frequent.sort(key=lambda item: (-item[1], item[0].casefold()))
    absent = [
        {
            "keyword": keyword,
            "count": count,
            "dictionary": profile_skills.by_name(keyword) is not None,
        }
        for keyword, count in frequent
        if not profile_cv.names(cv.text, keyword)
    ]

    rare = []
    for name in sorted(in_cv):
        skill = profile_skills.by_name(name)
        row = asked.get(name)
        share = row["share"] if row else 0.0
        if skill is not None and skill.technology and demand["total"] and share < RARE_SHARE:
            rare.append(
                {
                    "name": name,
                    "category": skill.category,
                    "count": row["count"] if row else 0,
                    "share": share,
                }
            )
    rare.sort(key=lambda row: (row["count"], row["name"].casefold()))
    top = technologies[:TOP]
    return {
        "cv": True,
        "digest": cv.digest,
        "profile": profile is not None,
        "total": demand["total"],
        "coverage": {"named": sum(1 for row in top if row["name"] in in_cv), "of": len(top)},
        "easy": easy[:LISTED],
        "easy_more": max(0, len(easy) - LISTED),
        "lacking": lacking[:LISTED],
        "lacking_more": max(0, len(lacking) - LISTED),
        "other": other[:LISTED],
        "blockers": blockers,
        "analysed": analysed,
        "keywords": absent[:KEYWORDS],
        "keywords_in_cv": len(frequent) - len(absent),
        "rare": rare[:LISTED],
        # how many technologies of the dictionary the CV names
        "named": sum(
            1
            for name in in_cv
            if (skill := profile_skills.by_name(name)) is not None and skill.technology
        ),
    }

"""The What to learn section of the analytics report: the technologies the user's profile
lacks, ranked by how much learning each would give now.

``build`` takes the demand of the period from ``analytics.technologies`` and gives every
technology that is not known in the profile its points: the share of the vacancies that
name it, plus twice the share of the vacancies it would unlock, moved by its trend and by
its level in the profile (``points``). A vacancy is unlocked by a technology when it
passed the location and format rules and this is the only technology its description
requires that the profile does not know. ``best`` is the set of three that would unlock
the most, chosen as on the Skills page. The formula is in the constants here and shown on
the page; nothing is read from a description and no model is asked. The section is live:
it follows the profile as it is now. See docs/analytics.md#what-to-learn.

Usage:
    import job_radar.analytics.learning as analytics_learning
"""

import collections
import datetime as dt
import typing as t

import sqlalchemy.orm as sa_orm

import job_radar.ai.skills as ai_skills
import job_radar.analytics.periods as analytics_periods
import job_radar.analytics.technologies as analytics_technologies
import job_radar.analytics.trends as analytics_trends
import job_radar.profile.home as profile_home
import job_radar.profile.skills as profile_skills
import job_radar.profile.stack as profile_stack
import job_radar.scoring.skills as scoring_skills

# How many technologies are listed, and how many of them are the advice of the period,
# compared with the advice of the period before.
LISTED = 10
TOP = 5
# How many technologies the best set has.
BEST = 3
# A vacancy one step away counts this many times a vacancy that only names it.
UNLOCK_WEIGHT = 2
# What a trend does to the points.
RISING = 1.25
FALLING = 0.75
# What the level in the profile does: a blocker is something the user chose not to learn.
LEVELS = {"learnable": 1.0, analytics_technologies.UNKNOWN: 0.8, "blocker": 0.4}
KNOWN = "known"


def points(share: float, unlock_share: float, rising: bool, falling: bool, level: str) -> float:
    """The points of a technology, to one decimal: the formula of the section."""
    trend = RISING if rising else FALLING if falling else 1.0
    return round((share + UNLOCK_WEIGHT * unlock_share) * trend * LEVELS[level], 1)


def _missing(asked: analytics_technologies.Asked, level: dict[str, str]) -> set[str]:
    """The technologies a description requires that the profile does not know."""
    found = set()
    for name, requirement in asked.items():
        skill = profile_skills.by_name(name)
        required = requirement == scoring_skills.REQUIRED
        if required and skill is not None and skill.technology and level.get(name) != KNOWN:
            found.add(name)
    return found


def build(
    session: sa_orm.Session,
    period: analytics_periods.Period,
    tz: dt.tzinfo | None = None,
    *,
    profile: profile_stack.Profile | None = None,
) -> dict[str, t.Any]:
    """The ranking of the period with the parts of every place, the advice (the first
    ``TOP`` names) and the best set, as JSON-ready data. ``profile`` is the profile file
    of the settings when it is not given."""
    profile = profile if profile is not None else profile_home.current_profile()
    demand = analytics_technologies.build(
        session, period, tz, profile=profile or profile_stack.Profile()
    )
    total = demand["total"]
    level = analytics_technologies.levels(profile)
    # what stands between the user and every vacancy within reach
    missing = [
        _missing(vacancy.asked, level)
        for vacancy in analytics_technologies.vacancies(session, *period.bounds(tz))
        if vacancy.asked is not None and vacancy.passed
    ]
    missing = [names for names in missing if names]
    unlock = collections.Counter(next(iter(names)) for names in missing if len(names) == 1)
    rows = []
    for row in demand["rows"]:
        if not row["technology"] or row["level"] == KNOWN:
            continue
        unlock_share = analytics_trends.share(unlock[row["name"]], total)
        rows.append(
            {key: row[key] for key in ("name", "category", "level", "count", "share", "required")}
            | {
                "rising": row["rising"],
                "falling": row["falling"],
                "unlock": unlock[row["name"]],
                "unlock_share": unlock_share,
                "points": points(
                    row["share"], unlock_share, row["rising"], row["falling"], row["level"]
                ),
            }
        )
    rows.sort(key=lambda row: (-row["points"], -row["count"], row["name"].casefold()))
    rows = [row | {"place": place} for place, row in enumerate(rows[:LISTED], start=1)]
    best = ai_skills.best_set(missing, BEST)
    return {
        "total": total,
        "profile": profile is not None,
        "rows": rows,
        "top": [row["name"] for row in rows[:TOP]],
        "best": best,
        "best_unlocks": sum(1 for names in missing if names <= set(best)),
    }

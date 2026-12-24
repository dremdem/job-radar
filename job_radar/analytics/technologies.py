"""The Technologies section of the analytics report: which technologies the vacancies of a
period ask for, and what is moving.

``build`` takes every vacancy that arrived in the period and has a description that was
read (auto-ignored ones included, each once, by its latest description) and counts the
stored mentions of ``scoring.skills`` per entry of the skills dictionary: in how many
vacancies it is named, the share, in how many it is required or a nice-to-have, its place
among the technologies, and its level in the user's profile. Shares are compared with the
periods before by the rule of ``analytics.trends``: the ``rising`` and ``falling`` lists
and ``new_in_top``. ``pairs`` are the technologies most often named together. With
``role`` everything is narrowed to the vacancies whose title has this role
(``profile.titles``). ``listing`` gives the vacancies behind one number. Nothing is read
from a description here and no model is asked; the section is live and never stored. See
docs/analytics.md#technologies.

Usage:
    import job_radar.analytics.technologies as analytics_technologies
"""

import collections
import datetime as dt
import itertools
import typing as t

import sqlalchemy as sa
import sqlalchemy.orm as sa_orm

import job_radar.analytics.periods as analytics_periods
import job_radar.analytics.titles as analytics_titles
import job_radar.analytics.trends as analytics_trends
import job_radar.models as models
import job_radar.profile.home as profile_home
import job_radar.profile.skills as profile_skills
import job_radar.profile.stack as profile_stack
import job_radar.profile.titles as profile_titles
import job_radar.scoring.skills as scoring_skills

# "New in the top": how many places the top has.
TOP = 10
# How many rising and falling technologies and how many pairs are listed.
TREND_LISTED = 8
PAIRS = 10
# A pair stands on at least this many vacancies.
PAIR_MIN = 3
# A technology named by more than this share (%) of the vacancies goes with everything:
# it is left out of the pairs.
EVERYWHERE = 50.0
# The level of a technology the profile does not list.
UNKNOWN = "unknown"

# What one vacancy asks for: skill -> requirement (``None``: named, no more is known).
Asked = dict[str, str | None]


class Vacancy(t.NamedTuple):
    """A vacancy of a period as this section sees it: its role by the title and, when it
    has a description that was read, what the description asks for."""

    id: int
    role: str
    created: dt.datetime
    # ``None``: no description was read
    asked: Asked | None
    # not auto-ignored for the location or the work format
    passed: bool


def vacancies(session: sa_orm.Session, start: dt.datetime, end: dt.datetime) -> list[Vacancy]:
    """Every vacancy that arrived from ``start`` to ``end``, newest first, each with what
    its latest read description asks for."""
    arrived = (
        models.Opportunity.created_at >= start,
        models.Opportunity.created_at < end,
    )
    latest = dict(
        session.execute(
            sa.select(models.SourceRecord.opportunity_id, sa.func.max(models.JobSnapshot.id))
            .join(models.JobSnapshot, models.JobSnapshot.source_record_id == models.SourceRecord.id)
            .join(models.Opportunity, models.Opportunity.id == models.SourceRecord.opportunity_id)
            .where(*arrived, models.JobSnapshot.skills_version.is_not(None))
            .group_by(models.SourceRecord.opportunity_id)
        ).all()
    )
    # One answer per skill: a more trusted source overrides, as in ``scoring_skills.resolved``.
    trust = {source: n for n, source in enumerate(scoring_skills.SOURCES)}
    answers: dict[int, dict[str, tuple[int, str | None]]] = collections.defaultdict(dict)
    for opportunity_id, snapshot_id, skill, requirement, source in session.execute(
        sa.select(
            models.OpportunitySkill.opportunity_id,
            models.OpportunitySkill.snapshot_id,
            models.OpportunitySkill.skill,
            models.OpportunitySkill.requirement,
            models.OpportunitySkill.source,
        )
        .join(models.Opportunity, models.Opportunity.id == models.OpportunitySkill.opportunity_id)
        .where(*arrived)
    ):
        if latest.get(opportunity_id) != snapshot_id:
            continue
        answer = answers[opportunity_id]
        if skill not in answer or trust[source] >= answer[skill][0]:
            answer[skill] = (trust[source], requirement)
    found = []
    for opportunity_id, title, created, state, rule in session.execute(
        sa.select(
            models.Opportunity.id,
            models.Opportunity.title,
            models.Opportunity.created_at,
            models.Opportunity.state,
            models.Opportunity.auto_ignore_reason,
        )
        .where(*arrived)
        .order_by(models.Opportunity.created_at.desc(), models.Opportunity.id.desc())
    ):
        asked = None
        if opportunity_id in latest:
            asked = {
                skill: requirement
                for skill, (_, requirement) in answers[opportunity_id].items()
                if requirement != scoring_skills.NOT_NEEDED
            }
        moment = created if created.tzinfo else created.replace(tzinfo=dt.UTC)
        role = profile_titles.parse(title).role
        passed = analytics_titles.passed(state, rule)
        found.append(Vacancy(opportunity_id, role, moment, asked, passed))
    return found


def levels(profile: profile_stack.Profile | None) -> dict[str, str]:
    """Dictionary name -> known / learnable / blocker, for what the profile lists under
    any name the dictionary has for it."""
    if profile is None:
        return {}
    found: dict[str, str] = {}
    # the last one wins, as in ``Profile.level``: known over blocker over learnable
    for level, names in (
        ("learnable", profile.learnable),
        ("blocker", profile.blockers),
        ("known", profile.known),
    ):
        for name in names:
            skill = profile_skills.by_name(name)
            if skill is not None:
                found[skill.name] = level
    return found


def _ranks(counter: collections.Counter[str]) -> dict[str, int]:
    """The place of every technology by its count, 1 the most asked; the same count shares
    a place, and the next one comes as many places lower."""
    ranks: dict[str, int] = {}
    place = 0
    last = None
    technologies = [
        (name, count)
        for name, count in counter.items()
        if count and (skill := profile_skills.by_name(name)) is not None and skill.technology
    ]
    for n, (name, count) in enumerate(sorted(technologies, key=lambda item: -item[1]), start=1):
        if count != last:
            place, last = n, count
        ranks[name] = place
    return ranks


def _pairs(described: list[Asked], counts: collections.Counter[str]) -> list[dict[str, t.Any]]:
    total = len(described)
    usual = {
        name
        for name, count in counts.items()
        if (skill := profile_skills.by_name(name)) is not None
        and skill.technology
        and 100 * count / total <= EVERYWHERE
    }
    together: collections.Counter[tuple[str, str]] = collections.Counter()
    for asked in described:
        names = sorted((name for name in asked if name in usual), key=str.casefold)
        together.update(itertools.combinations(names, 2))
    found = []
    for (a, b), count in together.items():
        related = b in _family(a) or a in _family(b)
        if count >= PAIR_MIN and not related:
            found.append(
                {"a": a, "b": b, "count": count, "share": analytics_trends.share(count, total)}
            )
    found.sort(key=lambda pair: (-pair["count"], pair["a"].casefold(), pair["b"].casefold()))
    return found[:PAIRS]


def _family(name: str) -> set[str]:
    """The parents of a dictionary entry, up to the top."""
    found: set[str] = set()
    skill = profile_skills.by_name(name)
    while skill is not None and skill.parent and skill.parent not in found:
        found.add(skill.parent)
        skill = profile_skills.by_name(skill.parent)
    return found


def build(
    session: sa_orm.Session,
    period: analytics_periods.Period,
    tz: dt.tzinfo | None = None,
    *,
    role: str | None = None,
    profile: profile_stack.Profile | None = None,
) -> dict[str, t.Any]:
    """The technologies of the period with their counts, shares, places and trends, the
    pairs and the roles to narrow by, as JSON-ready data. ``profile`` is the profile file
    of the settings when it is not given."""
    periods = [period, *analytics_trends.earlier(period)]
    bounds = [p.bounds(tz) for p in periods]
    arrived_all = vacancies(session, bounds[-1][0], bounds[0][1])
    described: list[list[Asked]] = [[] for _ in periods]
    arrived = 0
    per_role: collections.Counter[str] = collections.Counter()
    for vacancy in arrived_all:
        n = next(i for i, (start, end) in enumerate(bounds) if start <= vacancy.created < end)
        if n == 0 and vacancy.asked is not None:
            per_role[vacancy.role] += 1
        if role and vacancy.role != role:
            continue
        arrived += n == 0
        if vacancy.asked is not None:
            described[n].append(vacancy.asked)

    totals = [len(asked) for asked in described]
    total = totals[0]
    counts = [collections.Counter(name for asked in one for name in asked) for one in described]
    required: collections.Counter[str] = collections.Counter()
    nice: collections.Counter[str] = collections.Counter()
    for asked in described[0]:
        required.update(name for name, need in asked.items() if need == scoring_skills.REQUIRED)
        nice.update(name for name, need in asked.items() if need == scoring_skills.NICE)
    ranks = _ranks(counts[0])
    ranks_before = _ranks(counts[1]) if len(counts) > 1 else {}
    level = levels(profile if profile is not None else profile_home.current_profile())

    def row(name: str) -> dict[str, t.Any] | None:
        skill = profile_skills.by_name(name)
        if skill is None:
            # stored with a dictionary that had this entry; the next backfill removes it
            return None
        count = counts[0][name]
        before = [
            (counter[name], size) for counter, size in zip(counts[1:], totals[1:], strict=True)
        ]
        trend = analytics_trends.compare(count, total, before)
        return {
            "name": name,
            "category": skill.category,
            "technology": skill.technology,
            "count": count,
            "share": analytics_trends.share(count, total),
            "required": required[name],
            "nice": nice[name],
            "share_before": trend.before,
            "share_average": trend.average,
            "rising": trend.rising,
            "falling": trend.falling,
            "rank": ranks.get(name),
            "rank_before": ranks_before.get(name),
            "level": level.get(name, UNKNOWN),
        }

    seen = set().union(*counts) if total else set()
    every = [found for name in seen if (found := row(name)) is not None]
    every.sort(key=lambda found: (-found["count"], found["name"].casefold()))
    technologies = [found for found in every if found["technology"]]
    rising = [found for found in technologies if found["rising"]]
    rising.sort(key=lambda found: (found["share_average"] - found["share"], found["name"]))
    falling = [found for found in technologies if found["falling"]]
    falling.sort(key=lambda found: (found["share"] - found["share_average"], found["name"]))
    new_in_top = [
        found["name"]
        for found in technologies
        if totals[1:]
        and totals[1]
        and found["count"] >= analytics_trends.MIN
        and found["rank"] <= TOP
        and (found["rank_before"] is None or found["rank_before"] > TOP)
    ]
    labels = profile_titles.ROLES
    order = list(labels)
    return {
        "role": role or None,
        "roles": [
            {"key": key, "label": labels[key], "count": count}
            for key, count in sorted(
                per_role.items(), key=lambda item: (-item[1], order.index(item[0]))
            )
        ],
        "arrived": arrived,
        "total": total,
        "rows": [found for found in every if found["count"]],
        "rising": rising[:TREND_LISTED],
        "falling": falling[:TREND_LISTED],
        "new_in_top": new_in_top,
        "pairs": _pairs(described[0], counts[0]) if total else [],
        # how many periods before this one had vacancies to compare with
        "compared": sum(1 for size in totals[1:] if size),
    }


def listing(
    session: sa_orm.Session,
    period: analytics_periods.Period,
    technology: str,
    tz: dt.tzinfo | None = None,
    *,
    role: str | None = None,
    requirement: str | None = None,
    other: str | None = None,
) -> list[tuple[models.Opportunity, str | None]]:
    """The vacancies of the period whose description names ``technology``, newest first,
    each with what it says about it. ``requirement`` keeps the ones that require it or
    call it a nice-to-have, ``other`` the ones that name this technology too, ``role``
    the ones of a role."""
    asked_as: dict[int, str | None] = {}
    for vacancy in vacancies(session, *period.bounds(tz)):
        asked = vacancy.asked or {}
        if technology not in asked or (role and vacancy.role != role):
            continue
        if (requirement and asked[technology] != requirement) or (other and other not in asked):
            continue
        asked_as[vacancy.id] = asked[technology]
    if not asked_as:
        return []
    found = session.scalars(
        sa.select(models.Opportunity)
        .options(sa_orm.joinedload(models.Opportunity.company))
        .where(models.Opportunity.id.in_(asked_as))
        .order_by(models.Opportunity.created_at.desc(), models.Opportunity.id.desc())
    )
    return [(opportunity, asked_as[opportunity.id]) for opportunity in found]

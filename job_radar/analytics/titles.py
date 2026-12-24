"""The Who is wanted section of the analytics report: the vacancies of a period by what
their titles say.

``build`` takes every vacancy that arrived in the period, auto-ignored ones included
(this is the market as the sources show it, not the queue), reads each title with
``profile.titles`` and counts per role: how many, the share, how many passed the location
and format rules, the average score and how many went on to Interested or Applied. The
same for seniority and main language. Shares are compared with the period before and with
the average of the ``PREVIOUS`` periods before: a role or a title word whose share grew
well above that average is ``rising`` (the rule is ``analytics.trends``). Titles no rule
matches are listed, so a rule can be added. Like the other cohort sections it is live:
counted from the data as it is now and never stored. See docs/analytics.md#who-is-wanted.

Usage:
    import job_radar.analytics.titles as analytics_titles
"""

import collections
import datetime as dt
import re
import statistics
import typing as t

import sqlalchemy as sa
import sqlalchemy.orm as sa_orm

import job_radar.analytics.periods as analytics_periods
import job_radar.analytics.trends as analytics_trends
import job_radar.models as models
import job_radar.profile.titles as profile_titles
import job_radar.review.reasons as review_reasons

_STATE = models.OpportunityState
# The rule of a rising share, see ``analytics.trends``.
PREVIOUS = analytics_trends.PREVIOUS
RISING_FACTOR = analytics_trends.FACTOR
RISING_MIN = analytics_trends.MIN
# How many languages, rising words and unmatched titles are listed.
TOP_LANGUAGES = 8
TOP_WORDS = 10
OTHER_LISTED = 50
# The key of "the title does not say" among the seniorities and the languages.
NONE = "none"
# An auto-ignored vacancy did not pass the location and format rules when its reason is
# one of these groups of ``review.reasons``.
NOT_PASSED = {"location", "work_format"}
WENT_ON = (_STATE.INTERESTED, _STATE.APPLIED)
# A word of a title: letters and digits, with the signs of "c++", "c#", "node.js", "ai/ml".
_WORD = re.compile(r"[^\W_]+(?:[+#./][^\W_]+)*[+#]*")
# Words every title has: they say nothing about what is new.
_STOP = """
senior sr junior jr middle mid lead staff principal engineer engineers engineering
developer developers software remote and or of the in for with to at from on a an
ii iii level work home full time part contract hybrid fully only team
m/f/d m/w/d f/m/d f/m/x w/m/d all genders us uk eu emea usa europe
разработчик инженер программист старший ведущий по на для удаленно удалённо
"""
STOP = frozenset(_STOP.split())


def words(title: str) -> set[str]:
    """The words of a title that can tell a trend, in lower case, each once."""
    found = {match.group().lower() for match in _WORD.finditer(title)}
    return {word for word in found if len(word) > 1 and not word.isdigit() and word not in STOP}


def passed(state: models.OpportunityState, auto_ignore_reason: str | None) -> bool:
    """Whether a vacancy passed the location and format rules: it is not auto-ignored for
    one of them."""
    if state is not _STATE.AUTO_IGNORE:
        return True
    return review_reasons.from_rule(auto_ignore_reason).group not in NOT_PASSED


def build(
    session: sa_orm.Session, period: analytics_periods.Period, tz: dt.tzinfo | None = None
) -> dict[str, t.Any]:
    """The roles, seniorities and languages of the period with their counts and shares,
    the rising words and the unmatched titles, as JSON-ready data."""
    periods = [period, *analytics_trends.earlier(period)]
    bounds = [p.bounds(tz) for p in periods]
    totals = [0] * len(periods)
    roles = [collections.Counter[str]() for _ in periods]
    levels = [collections.Counter[str]() for _ in periods]
    languages = [collections.Counter[str]() for _ in periods]
    named = [collections.Counter[str]() for _ in periods]
    passed_rules: collections.Counter[str] = collections.Counter()
    went_on: collections.Counter[str] = collections.Counter()
    scores: dict[str, list[float]] = collections.defaultdict(list)
    other: list[dict[str, t.Any]] = []
    for opportunity_id, title, state, auto_ignore_reason, score, created in session.execute(
        sa.select(
            models.Opportunity.id,
            models.Opportunity.title,
            models.Opportunity.state,
            models.Opportunity.auto_ignore_reason,
            models.Opportunity.score,
            models.Opportunity.created_at,
        )
        .where(
            models.Opportunity.created_at >= bounds[-1][0],
            models.Opportunity.created_at < bounds[0][1],
        )
        .order_by(models.Opportunity.created_at.desc(), models.Opportunity.id.desc())
    ):
        moment = created if created.tzinfo else created.replace(tzinfo=dt.UTC)
        n = next(i for i, (start, end) in enumerate(bounds) if start <= moment < end)
        parsed = profile_titles.parse(title)
        totals[n] += 1
        roles[n][parsed.role] += 1
        levels[n][parsed.seniority or NONE] += 1
        languages[n][parsed.language or NONE] += 1
        named[n].update(words(title or ""))
        if n:
            continue
        passed_rules[parsed.role] += passed(state, auto_ignore_reason)
        went_on[parsed.role] += state in WENT_ON
        if score is not None:
            scores[parsed.role].append(score)
        if parsed.role == profile_titles.OTHER and len(other) < OTHER_LISTED:
            other.append({"id": opportunity_id, "title": title})

    total = totals[0]

    def row(counters: list[collections.Counter[str]], key: str, label: str) -> dict[str, t.Any]:
        count = counters[0][key]
        before = [
            (counter[key], size) for counter, size in zip(counters[1:], totals[1:], strict=True)
        ]
        trend = analytics_trends.compare(count, total, before)
        return {
            "key": key,
            "label": label,
            "count": count,
            "share": analytics_trends.share(count, total),
            "share_before": trend.before,
            "share_average": trend.average,
            "rising": trend.rising,
        }

    order = list(profile_titles.ROLES)
    role_rows = [
        row(roles, key, profile_titles.ROLES[key])
        | {
            "passed": passed_rules[key],
            "went_on": went_on[key],
            "score": round(statistics.fmean(scores[key]), 1) if scores[key] else None,
        }
        for key in sorted(roles[0], key=lambda key: (-roles[0][key], order.index(key)))
    ]
    level_labels = profile_titles.LEVELS | {NONE: "Not stated"}
    level_rows = [row(levels, key, label) for key, label in level_labels.items() if levels[0][key]]
    top = [name for name, _ in languages[0].most_common() if name != NONE][:TOP_LANGUAGES]
    language_rows = [row(languages, name, name) for name in top]
    if languages[0][NONE]:
        language_rows.append(row(languages, NONE, "Not named"))
    rising = [word for word in (row(named, word, word) for word in named[0]) if word["rising"]]
    rising.sort(key=lambda word: (-(word["share"] - word["share_average"]), word["key"]))
    return {
        "total": total,
        "passed": sum(passed_rules.values()),
        "roles": role_rows,
        "seniority": level_rows,
        "languages": language_rows,
        "words": rising[:TOP_WORDS],
        "other": other,
        "other_count": roles[0][profile_titles.OTHER],
        # how many periods before this one had vacancies to compare with
        "compared": sum(1 for size in totals[1:] if size),
    }

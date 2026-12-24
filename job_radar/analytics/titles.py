"""The Who is wanted section of the analytics report: the vacancies of a period by what
their titles say.

``build`` takes every vacancy that arrived in the period, auto-ignored ones included
(this is the market as the sources show it, not the queue), reads each title with
``profile.titles`` and counts per role: how many, the share, how many passed the location
and format rules, the average score and how many went on to Interested or Applied. The
same for seniority and main language. Shares are compared with the period before and with
the average of the ``PREVIOUS`` periods before: a role or a title word whose share grew
well above that average is ``rising``. Titles no rule matches are listed, so a rule can be
added. Like the other cohort sections it is live: counted from the data as it is now and
never stored. See docs/analytics.md#who-is-wanted.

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
import job_radar.models as models
import job_radar.profile.titles as profile_titles
import job_radar.review.reasons as review_reasons

_STATE = models.OpportunityState
# How many periods before this one the average is taken over.
PREVIOUS = 4
# A share is rising when it is at least this many times the average before ...
RISING_FACTOR = 1.5
# ... and stands on at least this many vacancies, so one new title is not a trend.
RISING_MIN = 3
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


def _share(count: int, total: int) -> float:
    return round(100 * count / total, 1) if total else 0.0


def _passed(state: models.OpportunityState, auto_ignore_reason: str | None) -> bool:
    if state is not _STATE.AUTO_IGNORE:
        return True
    return review_reasons.from_rule(auto_ignore_reason).group not in NOT_PASSED


def _earlier(period: analytics_periods.Period) -> list[analytics_periods.Period]:
    """The ``PREVIOUS`` periods before this one, the nearest first; none for a run of days
    that is not a period of the settings."""
    length = analytics_periods.length_of(period)
    found: list[analytics_periods.Period] = []
    while length and len(found) < PREVIOUS:
        found.append(analytics_periods.previous(length, found[-1] if found else period))
    return found


def _compared(
    count: int, total: int, before: list[tuple[int, int]]
) -> tuple[float | None, float | None, bool]:
    """The share in the period before, the average share over the periods before that
    had vacancies, and whether the share now is rising against that average. ``before``
    is (count, total) per earlier period, the nearest first."""
    shares = [100 * n / size for n, size in before if size]
    if not shares:
        return None, None, False
    average = statistics.fmean(shares)
    now = 100 * count / total if total else 0.0
    rising = count >= RISING_MIN and now >= RISING_FACTOR * average and now > average
    last = _share(*before[0]) if before[0][1] else None
    return last, round(average, 1), rising


def build(
    session: sa_orm.Session, period: analytics_periods.Period, tz: dt.tzinfo | None = None
) -> dict[str, t.Any]:
    """The roles, seniorities and languages of the period with their counts and shares,
    the rising words and the unmatched titles, as JSON-ready data."""
    periods = [period, *_earlier(period)]
    bounds = [p.bounds(tz) for p in periods]
    totals = [0] * len(periods)
    roles = [collections.Counter[str]() for _ in periods]
    levels = [collections.Counter[str]() for _ in periods]
    languages = [collections.Counter[str]() for _ in periods]
    named = [collections.Counter[str]() for _ in periods]
    passed: collections.Counter[str] = collections.Counter()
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
        passed[parsed.role] += _passed(state, auto_ignore_reason)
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
        last, average, rising = _compared(count, total, before)
        return {
            "key": key,
            "label": label,
            "count": count,
            "share": _share(count, total),
            "share_before": last,
            "share_average": average,
            "rising": rising,
        }

    order = list(profile_titles.ROLES)
    role_rows = [
        row(roles, key, profile_titles.ROLES[key])
        | {
            "passed": passed[key],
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
        "passed": sum(passed.values()),
        "roles": role_rows,
        "seniority": level_rows,
        "languages": language_rows,
        "words": rising[:TOP_WORDS],
        "other": other,
        "other_count": roles[0][profile_titles.OTHER],
        # how many periods before this one had vacancies to compare with
        "compared": sum(1 for size in totals[1:] if size),
    }

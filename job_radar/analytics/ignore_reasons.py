"""The Ignore reasons section of the analytics report: why the vacancies of a period were
dropped.

``build`` takes the vacancies that arrived in the period and are ignored now, by a rule
or by hand, gives each one reason in one of the groups of ``review.reasons`` (location,
work format, language, stack, ...) and counts per group: how many, from which origin (by
hand, a rule, Claude) and the most frequent details (countries, technologies). It also
lists the vacancies where your decision went against Claude's verdict. Like the other
cohort sections it is live: counted from the data as it is now and never stored. See
docs/analytics.md#ignore-reasons.

Usage:
    import job_radar.analytics.ignore_reasons as analytics_ignore_reasons
"""

import collections
import datetime as dt
import typing as t

import sqlalchemy as sa
import sqlalchemy.orm as sa_orm

import job_radar.analytics.periods as analytics_periods
import job_radar.models as models
import job_radar.review.reasons as review_reasons

_STATE = models.OpportunityState
# How many details a group lists.
TOP = 5
# Your decision against Claude's verdict: key -> (label, verdict, the states that disagree).
DISAGREEMENTS: dict[str, tuple[str, str, tuple[models.OpportunityState, ...]]] = {
    "applied_after_skip": (
        "Claude said skip, you went on",
        "skip",
        (_STATE.INTERESTED, _STATE.APPLIED),
    ),
    "ignored_after_apply": ("Claude said apply, you ignored", "apply", (_STATE.IGNORE,)),
}


def _verdicts(session: sa_orm.Session, arrived: tuple) -> dict[int, dict[str, t.Any]]:
    """The result of the latest finished Claude analysis of each vacancy of the period."""
    found: dict[int, dict[str, t.Any]] = {}
    for opportunity_id, result in session.execute(
        sa.select(models.ClaudeAnalysis.opportunity_id, models.ClaudeAnalysis.result)
        .join(models.Opportunity, models.Opportunity.id == models.ClaudeAnalysis.opportunity_id)
        .where(*arrived, models.ClaudeAnalysis.state == "done")
        .order_by(models.ClaudeAnalysis.id)
    ):
        if isinstance(result, dict):
            found[opportunity_id] = result
    return found


def _by_hand(session: sa_orm.Session, arrived: tuple) -> dict[int, review_reasons.Reason]:
    """The latest reason you gave for each vacancy of the period."""
    found: dict[int, review_reasons.Reason] = {}
    for opportunity_id, kind, detail in session.execute(
        sa.select(
            models.OpportunityNote.opportunity_id,
            models.OpportunityNote.kind,
            models.OpportunityNote.detail,
        )
        .join(models.Opportunity, models.Opportunity.id == models.OpportunityNote.opportunity_id)
        .where(*arrived)
        .order_by(models.OpportunityNote.created_at, models.OpportunityNote.id)
    ):
        if reason := review_reasons.from_note(kind, detail):
            found[opportunity_id] = reason
    return found


def reason_of(
    state: models.OpportunityState,
    auto_ignore_reason: str | None,
    by_hand: review_reasons.Reason | None,
    verdict: dict[str, t.Any] | None,
) -> review_reasons.Reason | None:
    """The one reason an ignored vacancy is counted under; None when it is not ignored.

    Auto-ignored: what the rule wrote. Ignored by hand: the reason you gave; without one,
    the reason of Claude's ``skip`` verdict you followed; without that, no reason."""
    if state is _STATE.AUTO_IGNORE:
        return review_reasons.from_rule(auto_ignore_reason)
    if state is not _STATE.IGNORE:
        return None
    return (
        by_hand
        or review_reasons.from_claude(verdict)
        or review_reasons.Reason("none", "", review_reasons.HAND)
    )


def build(
    session: sa_orm.Session, period: analytics_periods.Period, tz: dt.tzinfo | None = None
) -> dict[str, t.Any]:
    """The groups with their counts, origins and top details, and the disagreements with
    Claude, as JSON-ready data."""
    start, end = period.bounds(tz)
    arrived = (models.Opportunity.created_at >= start, models.Opportunity.created_at < end)
    by_hand = _by_hand(session, arrived)
    verdicts = _verdicts(session, arrived)
    counts: collections.Counter[str] = collections.Counter()
    origins: dict[str, collections.Counter[str]] = collections.defaultdict(collections.Counter)
    details: dict[str, collections.Counter[str]] = collections.defaultdict(collections.Counter)
    # the spelling seen first is the one shown: "USA", not "usa"
    spelling: dict[str, str] = {}
    disagree: dict[str, list[dict[str, t.Any]]] = {key: [] for key in DISAGREEMENTS}
    analysed = 0
    for opportunity_id, title, state, auto_ignore_reason in session.execute(
        sa.select(
            models.Opportunity.id,
            models.Opportunity.title,
            models.Opportunity.state,
            models.Opportunity.auto_ignore_reason,
        )
        .where(*arrived)
        .order_by(models.Opportunity.created_at.desc(), models.Opportunity.id.desc())
    ):
        verdict = verdicts.get(opportunity_id)
        if verdict is not None:
            analysed += 1
            for key, (_, said, states) in DISAGREEMENTS.items():
                if verdict.get("verdict") == said and state in states:
                    disagree[key].append({"id": opportunity_id, "title": title})
        reason = reason_of(state, auto_ignore_reason, by_hand.get(opportunity_id), verdict)
        if reason is None:
            continue
        counts[reason.group] += 1
        origins[reason.group][reason.origin] += 1
        if reason.detail:
            shown = spelling.setdefault(reason.detail.casefold(), reason.detail)
            details[reason.group][shown] += 1
    total = sum(counts.values())
    order = list(review_reasons.GROUPS)
    groups = [
        {
            "key": key,
            "label": review_reasons.GROUPS[key],
            "count": count,
            "share": round(100 * count / total),
            "origins": {origin: origins[key][origin] for origin in review_reasons.ORIGINS},
            "top": [[detail, n] for detail, n in details[key].most_common(TOP)],
        }
        for key, count in sorted(counts.items(), key=lambda item: (-item[1], order.index(item[0])))
    ]
    return {
        "total": total,
        "groups": groups,
        "origins": {
            origin: sum(group["origins"][origin] for group in groups)
            for origin in review_reasons.ORIGINS
        },
        "analysed": analysed,
        "disagree": disagree,
    }

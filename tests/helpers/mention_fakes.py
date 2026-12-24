"""Vacancies with a description that was read and the skills it names, written straight
into the tables the demand analytics count.

Shared by the tests of the Technologies and What to learn sections.
"""

import datetime as dt
import itertools

import job_radar.dedup as dedup
import job_radar.models as models

_ids = itertools.count(1)


def describe(
    session,
    opportunity: models.Opportunity,
    skills: dict[str, str | None],
    source: str = "regex",
) -> models.JobSnapshot:
    """A description of the vacancy that was read, with the skills it names."""
    n = next(_ids)
    record = models.SourceRecord(
        source_type=models.SourceType.HIMALAYAS,
        external_id=f"job-{n}",
        opportunity_id=opportunity.id,
    )
    snapshot = models.JobSnapshot(
        source_record=record, raw_text="text", content_hash=f"hash-{n}", skills_version="test"
    )
    session.add_all([record, snapshot])
    session.flush()
    mention(session, snapshot, opportunity, skills, source)
    return snapshot


def mention(session, snapshot, opportunity, skills: dict[str, str | None], source: str) -> None:
    for name, requirement in skills.items():
        session.add(
            models.OpportunitySkill(
                snapshot_id=snapshot.id,
                opportunity_id=opportunity.id,
                skill=name,
                requirement=requirement,
                source=source,
            )
        )


def add(
    session,
    title: str,
    skills: dict[str, str | None] | list[str] | None,
    *,
    weeks_ago: int = 0,
    times: int = 1,
    state: models.OpportunityState = models.OpportunityState.NEW,
    rule: str | None = None,
) -> models.Opportunity:
    """``times`` vacancies with this title; ``skills`` is what their description names
    (a list: named, no more is known), ``None`` for a vacancy without a description."""
    created = dt.datetime(2026, 12, 8, 10, tzinfo=dt.UTC) - dt.timedelta(weeks=weeks_ago)
    named = dict.fromkeys(skills) if isinstance(skills, list) else skills
    for _ in range(times):
        opportunity = models.Opportunity(
            title=title,
            company=dedup.get_or_create_company(session, "Acme"),
            state=state,
            auto_ignore_reason=rule,
            created_at=created,
        )
        session.add(opportunity)
        session.flush()
        if named is not None:
            describe(session, opportunity, named)
    return opportunity

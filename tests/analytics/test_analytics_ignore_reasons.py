"""Tests for job_radar.analytics.ignore_reasons: the ignored vacancies of a period counted
by the group of their reason, with origins and top details, and the decisions that went
against Claude's verdict (docs/analytics.md#ignore-reasons).
"""

import datetime as dt

import job_radar.analytics.ignore_reasons as analytics_ignore_reasons
import job_radar.analytics.periods as analytics_periods
import job_radar.analytics.reports as analytics_reports
import job_radar.dedup as dedup
import job_radar.models as models

WEEK = analytics_periods.Period(dt.date(2026, 12, 7), dt.date(2026, 12, 14))
STATE = models.OpportunityState
KIND = models.NoteKind
_N = 0


def at(text: str) -> dt.datetime:
    return dt.datetime.fromisoformat(text).replace(tzinfo=dt.UTC)


def vacancy(
    session,
    state: models.OpportunityState,
    *,
    rule: str | None = None,
    note: tuple[models.NoteKind, str | None] | None = None,
    claude: dict | None = None,
    created: str = "2026-12-08T10:00:00",
) -> models.Opportunity:
    global _N
    _N += 1
    company = dedup.get_or_create_company(session, "Acme")
    opportunity = models.Opportunity(
        title=f"Vacancy {_N}",
        company=company,
        state=state,
        auto_ignore_reason=rule,
        created_at=at(created),
    )
    session.add(opportunity)
    session.flush()
    if note:
        session.add(
            models.OpportunityNote(
                opportunity_id=opportunity.id, company_id=company.id, kind=note[0], detail=note[1]
            )
        )
    if claude:
        session.add(
            models.ClaudeAnalysis(
                opportunity_id=opportunity.id,
                state="done",
                model="test",
                prompt_version="1",
                result=claude,
            )
        )
    session.flush()
    return opportunity


def skip(kind: str, detail: str = "") -> dict:
    return {"verdict": "skip", "ignore_reason": {"kind": kind, "detail": detail}}


def build(session) -> dict:
    session.commit()
    return analytics_ignore_reasons.build(session, WEEK, dt.UTC)


def groups(session) -> dict[str, dict]:
    return {group["key"]: group for group in build(session)["groups"]}


def test_an_empty_period(session):
    data = build(session)
    assert (data["total"], data["groups"], data["analysed"]) == (0, [], 0)
    assert data["origins"] == {"hand": 0, "rule": 0, "claude": 0}
    assert data["disagree"] == {"applied_after_skip": [], "ignored_after_apply": []}


def test_only_ignored_vacancies_of_the_period_are_counted(session):
    vacancy(session, STATE.AUTO_IGNORE, rule="hybrid / on-site")
    vacancy(session, STATE.IGNORE, note=(KIND.SALARY, None))
    # not ignored, whatever was said about them
    vacancy(session, STATE.NEW, claude=skip("location", "EU only"))
    vacancy(session, STATE.INTERESTED, note=(KIND.STACK, "Java"))
    vacancy(session, STATE.APPLIED)
    # ignored, but arrived outside the period
    vacancy(session, STATE.AUTO_IGNORE, rule="hybrid / on-site", created="2026-12-06T10:00:00")
    vacancy(session, STATE.IGNORE, note=(KIND.SALARY, None), created="2026-12-14T00:00:00")
    data = build(session)
    assert data["total"] == 2
    assert {group["key"] for group in data["groups"]} == {"work_format", "salary"}


def test_the_three_origins_meet_in_one_group(session):
    vacancy(session, STATE.IGNORE, note=(KIND.ONLY_LOCATION, "USA"))
    vacancy(session, STATE.AUTO_IGNORE, rule="country: India (Pune, India)")
    vacancy(session, STATE.AUTO_IGNORE, rule="AI: only for US residents")
    vacancy(session, STATE.AUTO_IGNORE, rule="Claude: location: EU only")
    # ignored by hand without a reason, after Claude said skip for the location
    vacancy(session, STATE.IGNORE, claude=skip("location", "UK only"))
    vacancy(session, STATE.IGNORE, note=(KIND.STACK, "Java"))
    data = build(session)
    location = data["groups"][0]
    assert (location["key"], location["label"], location["count"]) == ("location", "Location", 5)
    assert location["origins"] == {"hand": 1, "rule": 2, "claude": 2}
    assert location["share"] == 83
    assert data["origins"] == {"hand": 2, "rule": 2, "claude": 2}


def test_the_reason_given_by_hand_wins_over_claude(session):
    vacancy(session, STATE.IGNORE, note=(KIND.SALARY, None), claude=skip("stack", "Go"))
    assert list(groups(session)) == ["salary"]


def test_the_latest_reason_by_hand_counts_and_a_free_note_does_not(session):
    opportunity = vacancy(session, STATE.IGNORE, note=(KIND.SALARY, None))
    company_id = opportunity.company_id
    session.add(
        models.OpportunityNote(
            opportunity_id=opportunity.id,
            company_id=company_id,
            kind=KIND.STACK,
            detail="Java",
            created_at=dt.datetime.now(dt.UTC) + dt.timedelta(minutes=1),
        )
    )
    session.add(
        models.OpportunityNote(
            opportunity_id=opportunity.id,
            company_id=company_id,
            kind=KIND.NOTE,
            detail="ask Anna",
            created_at=dt.datetime.now(dt.UTC) + dt.timedelta(minutes=2),
        )
    )
    assert list(groups(session)) == ["stack"]


def test_ignored_without_any_reason(session):
    vacancy(session, STATE.IGNORE)
    vacancy(session, STATE.IGNORE, claude={"verdict": "maybe"})
    vacancy(session, STATE.AUTO_IGNORE, rule="Claude: skip")
    found = groups(session)
    assert found["none"]["label"] == "No reason given"
    assert found["none"]["origins"] == {"hand": 2, "rule": 0, "claude": 1}


def test_top_details_ignore_case_and_keep_the_first_spelling(session):
    for detail in ("usa", "USA", "Usa", "Germany", "Germany", "India", "Brazil", "Spain", "Chile"):
        vacancy(session, STATE.IGNORE, note=(KIND.ONLY_LOCATION, detail))
    vacancy(session, STATE.IGNORE, note=(KIND.ONLY_LOCATION, None))
    top = groups(session)["location"]["top"]
    assert top[:2] == [["Usa", 3], ["Germany", 2]]
    assert len(top) == analytics_ignore_reasons.TOP


def test_groups_are_ordered_by_count_then_by_the_fixed_order(session):
    vacancy(session, STATE.IGNORE, note=(KIND.SALARY, None))
    vacancy(session, STATE.IGNORE, note=(KIND.STACK, None))
    vacancy(session, STATE.IGNORE, note=(KIND.CONTRACT, None))
    vacancy(session, STATE.IGNORE, note=(KIND.CONTRACT, None))
    data = build(session)
    assert [group["key"] for group in data["groups"]] == ["contract", "stack", "salary"]
    assert sum(group["count"] for group in data["groups"]) == data["total"] == 4


def test_decisions_against_the_verdict_of_claude(session):
    went_on = vacancy(session, STATE.APPLIED, claude=skip("salary"))
    liked = vacancy(session, STATE.INTERESTED, claude=skip("stack", "Go"))
    dropped = vacancy(session, STATE.IGNORE, claude={"verdict": "apply"})
    # agreements, a maybe, and a vacancy the rules took away are not disagreements
    vacancy(session, STATE.IGNORE, claude=skip("salary"))
    vacancy(session, STATE.APPLIED, claude={"verdict": "apply"})
    vacancy(session, STATE.IGNORE, claude={"verdict": "maybe"})
    vacancy(session, STATE.AUTO_IGNORE, rule="hybrid / on-site", claude={"verdict": "apply"})
    vacancy(session, STATE.NEW, claude=skip("salary"))
    # no analysis: nothing to disagree with
    vacancy(session, STATE.APPLIED)
    data = build(session)
    assert data["analysed"] == 8
    assert [row["id"] for row in data["disagree"]["applied_after_skip"]] == [liked.id, went_on.id]
    assert data["disagree"]["ignored_after_apply"] == [{"id": dropped.id, "title": dropped.title}]


def test_only_the_latest_finished_analysis_counts(session):
    opportunity = vacancy(session, STATE.APPLIED, claude=skip("salary"))
    session.add(
        models.ClaudeAnalysis(
            opportunity_id=opportunity.id,
            state="done",
            model="test",
            prompt_version="1",
            result={"verdict": "apply"},
        )
    )
    assert build(session)["disagree"]["applied_after_skip"] == []


def test_the_section_is_live_and_never_stored(session):
    vacancy(session, STATE.IGNORE, note=(KIND.SALARY, None))
    session.commit()
    section = next(s for s in analytics_reports.SECTIONS if s.key == "ignore_reasons")
    assert section.live
    assert "ignore_reasons" not in analytics_reports.build(session, WEEK, tz=dt.UTC)

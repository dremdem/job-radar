"""Tests for job_radar.analytics.sources: the vacancies of a period counted per source
that saw them first, the repeats, the Telegram channels
(docs/analytics.md#sources).
"""

import datetime as dt

import job_radar.analytics.periods as analytics_periods
import job_radar.analytics.reports as analytics_reports
import job_radar.analytics.sources as analytics_sources
import job_radar.dedup as dedup
import job_radar.models as models

WEEK = analytics_periods.Period(dt.date(2026, 12, 7), dt.date(2026, 12, 14))
STATE = models.OpportunityState
TYPE = models.SourceType
_N = 0


def at(text: str) -> dt.datetime:
    return dt.datetime.fromisoformat(text).replace(tzinfo=dt.UTC)


def vacancy(
    session,
    sources: list[tuple[models.SourceType, str]],
    state: models.OpportunityState = STATE.NEW,
    *,
    company: str = "Acme",
    created: str | None = None,
    score: float | None = None,
) -> models.Opportunity:
    """A vacancy with one source record per (type, first seen); it arrives with the first."""
    global _N
    _N += 1
    opportunity = models.Opportunity(
        title=f"Vacancy {_N}",
        company=dedup.get_or_create_company(session, company),
        state=state,
        score=score,
        created_at=at(created or sources[0][1]),
        state_changed_at=at("2026-12-12T10:00:00") if state is STATE.APPLIED else None,
    )
    session.add(opportunity)
    session.flush()
    for n, (source_type, seen) in enumerate(sources):
        session.add(
            models.SourceRecord(
                source_type=source_type,
                external_id=f"{_N}-{n}",
                opportunity_id=opportunity.id,
                first_seen_at=at(seen),
            )
        )
    session.flush()
    return opportunity


def rows(session, tz: dt.tzinfo = dt.UTC) -> dict[str, dict]:
    session.commit()
    return {row["key"]: row for row in analytics_sources.build(session, WEEK, tz)["rows"]}


def test_an_empty_period(session):
    assert analytics_sources.build(session, WEEK, dt.UTC) == {"rows": [], "channels": []}


def test_a_vacancy_seen_in_two_sources_counts_for_the_first(session):
    vacancy(
        session,
        [(TYPE.TELEGRAM, "2026-12-09T10:00:00"), (TYPE.HIMALAYAS, "2026-12-08T10:00:00")],
        created="2026-12-08T10:00:00",
    )
    found = rows(session)
    assert (found["himalayas"]["new"], found["himalayas"]["repeats"]) == (1, 0)
    assert (found["telegram"]["new"], found["telegram"]["repeats"]) == (0, 1)
    assert found["himalayas"]["label"] == "Himalayas"


def test_the_linkedin_kinds_are_one_source(session):
    vacancy(session, [(TYPE.LINKEDIN_ALERT, "2026-12-08T10:00:00")])
    vacancy(session, [(TYPE.LINKEDIN_CAPTURE, "2026-12-08T11:00:00")])
    vacancy(session, [(TYPE.LINKEDIN_SEARCH, "2026-12-08T12:00:00")])
    # the alert and the page of the same vacancy: not a repeat by another source
    vacancy(
        session,
        [
            (TYPE.LINKEDIN_ALERT, "2026-12-09T10:00:00"),
            (TYPE.LINKEDIN_CAPTURE, "2026-12-10T10:00:00"),
        ],
    )
    found = rows(session)
    assert list(found) == ["linkedin"]
    assert (found["linkedin"]["new"], found["linkedin"]["repeats"]) == (4, 0)


def test_an_ats_board_is_never_what_found_the_vacancy(session):
    # the original was looked up later; even an older date does not make it the source
    vacancy(
        session,
        [(TYPE.GREENHOUSE, "2026-12-07T10:00:00"), (TYPE.REMOTEOK, "2026-12-08T10:00:00")],
    )
    found = rows(session)
    assert list(found) == ["remoteok"] and found["remoteok"]["repeats"] == 0
    vacancy(session, [(TYPE.LEVER, "2026-12-08T10:00:00")])
    assert rows(session)["ats"]["new"] == 1


def test_a_vacancy_without_a_source_record(session):
    vacancy(session, [], created="2026-12-08T10:00:00")
    found = rows(session)
    assert (found["none"]["label"], found["none"]["new"]) == ("No source", 1)


def test_the_columns_follow_the_state_of_the_vacancy(session):
    for state, n in (
        (STATE.AUTO_IGNORE, 4),
        (STATE.NEW, 1),
        (STATE.IGNORE, 2),
        (STATE.INTERESTED, 1),
        (STATE.APPLIED, 2),
    ):
        for _ in range(n):
            vacancy(session, [(TYPE.JOBICY, "2026-12-08T10:00:00")], state)
    row = rows(session)["jobicy"]
    assert [row[key] for key in ("new", "auto_ignored", "to_review", "ignored")] == [10, 4, 1, 2]
    # applied ones were interesting too
    assert (row["interested"], row["applied"], row["applied_share"]) == (3, 2, 20)
    assert row["answered_share"] == 0


def test_shares_are_unknown_without_a_whole(session):
    vacancy(session, [(TYPE.JOBICY, "2026-12-08T10:00:00")])
    row = rows(session)["jobicy"]
    assert (row["applied_share"], row["answered_share"]) == (0, None)


def test_answers_and_interviews_of_the_applied_vacancies(session):
    vacancy(session, [(TYPE.HH, "2026-12-08T10:00:00")], STATE.APPLIED, company="Acme")
    vacancy(session, [(TYPE.HH, "2026-12-08T10:00:00")], STATE.APPLIED, company="Globex")
    vacancy(session, [(TYPE.HH, "2026-12-08T10:00:00")], STATE.APPLIED, company="Initech")
    # answered before you applied, to an ignored vacancy of another source: no answer here
    vacancy(session, [(TYPE.REMOTIVE, "2026-12-08T10:00:00")], STATE.IGNORE, company="Globex")
    acme = dedup.get_or_create_company(session, "Acme")
    globex = dedup.get_or_create_company(session, "Globex")
    session.add(
        models.Rejection(
            company_id=acme.id,
            source=models.RejectionSource.MANUAL,
            rejected_at=at("2026-12-20T10:00:00"),
        )
    )
    session.add(
        models.CompanyEvent(company_id=globex.id, kind="interview", at=at("2026-12-15T10:00:00"))
    )
    found = rows(session)
    row = found["hh"]
    assert (row["applied"], row["answered"], row["interview"]) == (3, 2, 1)
    assert row["answered_share"] == 67
    assert (found["remotive"]["answered"], found["remotive"]["interview"]) == (0, 0)


def test_the_average_score_and_claude_match(session):
    first = vacancy(session, [(TYPE.REMOTIVE, "2026-12-08T10:00:00")], score=6)
    second = vacancy(session, [(TYPE.REMOTIVE, "2026-12-08T10:00:00")], score=9)
    vacancy(session, [(TYPE.REMOTIVE, "2026-12-08T10:00:00")])
    for opportunity, state, match in (
        (first, "done", 40),
        # a newer finished analysis replaces the older one
        (first, "done", 60),
        (second, "done", 81),
        # not finished: not counted
        (second, "failed", 5),
    ):
        session.add(
            models.ClaudeAnalysis(
                opportunity_id=opportunity.id,
                state=state,
                model="test",
                prompt_version="1",
                result={"match": match},
            )
        )
    row = rows(session)["remotive"]
    assert (row["score"], row["match"]) == (7.5, 70)
    assert isinstance(row["match"], int)
    vacancy(session, [(TYPE.JOBICY, "2026-12-08T10:00:00")])
    row = rows(session)["jobicy"]
    assert (row["score"], row["match"]) == (None, None)


def test_a_vacancy_of_an_earlier_period_seen_again_is_a_repeat_only(session):
    vacancy(
        session,
        [(TYPE.LINKEDIN_ALERT, "2026-11-20T10:00:00"), (TYPE.TELEGRAM, "2026-12-08T10:00:00")],
    )
    # seen again outside the period: nothing here
    vacancy(
        session,
        [(TYPE.LINKEDIN_ALERT, "2026-12-08T10:00:00"), (TYPE.JOBICY, "2026-12-14T00:00:00")],
    )
    found = rows(session)
    assert (found["telegram"]["new"], found["telegram"]["repeats"]) == (0, 1)
    assert (found["linkedin"]["new"], found["linkedin"]["repeats"]) == (1, 0)
    assert "jobicy" not in found


def test_telegram_is_counted_per_channel_too(session):
    def post(opportunity: models.Opportunity | None, channel: str, n: int, when: str) -> None:
        session.add(
            models.TelegramPost(
                source=channel,
                chat=channel,
                message_id=n,
                posted_at=at(when),
                status="vacancy" if opportunity else "skipped",
                opportunity_id=opportunity.id if opportunity else None,
            )
        )

    first = vacancy(session, [(TYPE.TELEGRAM, "2026-12-08T10:00:00")], STATE.APPLIED)
    second = vacancy(session, [(TYPE.TELEGRAM, "2026-12-08T11:00:00")], STATE.AUTO_IGNORE)
    third = vacancy(session, [(TYPE.TELEGRAM, "2026-12-09T10:00:00")])
    # LinkedIn saw it first: the channel does not get it
    other = vacancy(
        session,
        [(TYPE.LINKEDIN_ALERT, "2026-12-08T10:00:00"), (TYPE.TELEGRAM, "2026-12-09T10:00:00")],
    )
    post(first, "python_jobs", 1, "2026-12-08T10:00:00")
    # reposted by another channel later: the first one keeps it
    post(first, "remote_it", 1, "2026-12-09T10:00:00")
    post(second, "python_jobs", 2, "2026-12-08T11:00:00")
    post(third, "remote_it", 2, "2026-12-09T10:00:00")
    post(other, "remote_it", 3, "2026-12-09T10:00:00")
    post(None, "remote_it", 4, "2026-12-09T10:00:00")
    session.commit()
    data = analytics_sources.build(session, WEEK, dt.UTC)
    channels = {row["key"]: row for row in data["channels"]}
    assert set(channels) == {"python_jobs", "remote_it"}
    assert (channels["python_jobs"]["new"], channels["python_jobs"]["applied"]) == (2, 1)
    assert channels["python_jobs"]["auto_ignored"] == 1
    assert channels["remote_it"]["new"] == 1
    assert channels["remote_it"]["repeats"] is None
    telegram = next(row for row in data["rows"] if row["key"] == "telegram")
    assert (telegram["new"], telegram["repeats"]) == (3, 1)


def test_the_rows_add_up_to_the_vacancies_of_the_period(session):
    vacancy(session, [(TYPE.LINKEDIN_ALERT, "2026-12-08T10:00:00")])
    vacancy(session, [(TYPE.TELEGRAM, "2026-12-08T10:00:00")], STATE.APPLIED)
    vacancy(session, [], created="2026-12-09T10:00:00")
    vacancy(session, [(TYPE.HH, "2026-12-06T10:00:00")])
    vacancy(session, [(TYPE.HH, "2026-12-14T00:00:00")])
    found = rows(session)
    assert sum(row["new"] for row in found.values()) == 3
    assert sum(row["applied"] for row in found.values()) == 1


def test_the_section_is_live_and_never_stored(session):
    vacancy(session, [(TYPE.HH, "2026-12-08T10:00:00")])
    session.commit()
    section = next(s for s in analytics_reports.SECTIONS if s.key == "sources")
    assert section.live
    assert "sources" not in analytics_reports.build(session, WEEK, tz=dt.UTC)

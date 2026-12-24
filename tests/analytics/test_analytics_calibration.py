"""Tests for job_radar.analytics.calibration: applications by bands of the rule score,
Claude's match and Claude's verdict, with the share that was answered
(docs/analytics.md#do-the-scores-predict-the-answer).
"""

import datetime as dt
import itertools

import job_radar.analytics.calibration as analytics_calibration
import job_radar.analytics.periods as analytics_periods
import job_radar.analytics.reports as analytics_reports
import job_radar.dedup as dedup
import job_radar.models as models

WEEK = analytics_periods.Period(dt.date(2026, 12, 7), dt.date(2026, 12, 14))
NOW = dt.datetime(2026, 12, 24, 5, tzinfo=dt.UTC)
SENT = dt.datetime(2026, 12, 8, 9, tzinfo=dt.UTC)
_ids = itertools.count(1)


def apply(
    session,
    *,
    score: float | None = None,
    match: int | None = None,
    verdict: str = "apply",
    answer: str | None = None,
    sent: dt.datetime = SENT,
    times: int = 1,
    linked: bool = True,
) -> None:
    """``times`` applications, each to a company of its own, tied to a vacancy with this
    score and this analysis by Claude; ``answer``: ``rejection``, ``interview`` or none."""
    for _ in range(times):
        company = dedup.get_or_create_company(session, f"Company {next(_ids)}")
        vacancy = models.Opportunity(title="Backend Engineer", company=company, score=score)
        session.add(vacancy)
        session.flush()
        session.add(
            models.Application(
                company=company, applied_at=sent, opportunity_id=vacancy.id if linked else None
            )
        )
        if match is not None:
            session.add(
                models.ClaudeAnalysis(
                    opportunity_id=vacancy.id,
                    state="done",
                    model="sonnet",
                    prompt_version="1",
                    result={"verdict": verdict, "match": match},
                )
            )
        after = sent + dt.timedelta(days=2)
        if answer == "rejection":
            session.add(
                models.Rejection(
                    company=company, source=models.RejectionSource.MANUAL, rejected_at=after
                )
            )
        elif answer == "interview":
            session.add(models.CompanyEvent(company_id=company.id, kind="interview", at=after))


def build(session, period: analytics_periods.Period = WEEK) -> dict:
    session.commit()
    return analytics_calibration.build(session, period, dt.UTC, NOW)


def measure(data: dict, key: str) -> dict:
    return next(one for one in data["measures"] if one["key"] == key)


def bands(data: dict, key: str) -> dict[str, dict]:
    return {band["key"]: band for band in measure(data, key)["bands"]}


def test_applications_by_bands_of_the_rule_score(session):
    apply(session, score=8.5, answer="interview", times=3)
    apply(session, score=9.0, answer="rejection", times=2)
    apply(session, score=8.0, times=5)
    apply(session, score=5.0, answer="rejection")
    apply(session, score=6.4, times=9)
    apply(session, score=4.9, times=2)
    # no score: counted as sent, in no band
    apply(session, times=3)
    # not tied to a vacancy
    apply(session, score=9.9, linked=False)

    data = build(session)
    assert data["sent"] == 26
    score = measure(data, "score")
    assert score["covered"] == 22
    assert [(band["label"], band["applications"]) for band in score["bands"]] == [
        ("under 5", 2),
        ("5 to 6.5", 10),
        ("6.5 to 8", 0),
        ("8 and up", 10),
    ]
    top = bands(data, "score")["top"]
    assert top | {"label": ""} == {
        "key": "top",
        "label": "",
        "applications": 10,
        "answered": 5,
        "interview": 3,
        "answered_share": 50.0,
        "interview_share": 30.0,
        "enough": True,
    }
    mid = bands(data, "score")["mid"]
    assert (mid["answered"], mid["answered_share"], mid["interview_share"]) == (1, 10.0, 0.0)
    # two applications: a share of them is not a number to act on
    low = bands(data, "score")["low"]
    assert (low["enough"], low["answered_share"], low["interview_share"]) == (False, None, None)
    assert score["reading"] == (
        "8 and up is answered more often than 5 to 6.5: 50.0% against 10.0%."
    )
    assert score["follows"] is True


def test_claudes_match_and_verdict(session):
    apply(session, match=85, verdict="apply", times=10)
    apply(session, match=80, verdict="apply", answer="rejection")
    apply(session, match=55, verdict="maybe", answer="interview", times=4)
    apply(session, match=45, verdict="maybe", times=6)
    apply(session, match=30, verdict="skip", answer="rejection", times=2)
    apply(session, score=7.0, times=2)

    data = build(session)
    match = measure(data, "match")
    assert match["covered"] == 23
    assert [(band["label"], band["applications"], band["answered"]) for band in match["bands"]] == [
        ("under 40%", 2, 2),
        ("40 to 60%", 10, 4),
        ("60 to 80%", 0, 0),
        ("80% and up", 11, 1),
    ]
    assert match["follows"] is False
    assert match["reading"] == (
        "80% and up is answered no more often than 40 to 60%: 9.1% against 40.0%."
    )
    verdict = measure(data, "verdict")
    assert [(band["key"], band["applications"]) for band in verdict["bands"]] == [
        ("skip", 2),
        ("maybe", 10),
        ("apply", 11),
    ]
    assert verdict["reading"].startswith("apply is answered no more often than maybe")


def test_the_latest_analysis_speaks(session):
    apply(session, match=30, verdict="skip", times=10)
    for vacancy in session.query(models.Opportunity):
        session.add(
            models.ClaudeAnalysis(
                opportunity_id=vacancy.id,
                state="done",
                model="sonnet",
                prompt_version="2",
                result={"verdict": "apply", "match": 90},
            )
        )
    # one that did not finish says nothing
    session.add(
        models.ClaudeAnalysis(
            opportunity_id=vacancy.id, state="failed", model="sonnet", prompt_version="2"
        )
    )

    data = build(session)
    assert bands(data, "match")["top"]["applications"] == 10
    assert bands(data, "verdict")["apply"]["applications"] == 10


def test_without_two_bands_there_is_nothing_to_compare(session):
    apply(session, score=8.5, times=10)
    apply(session, score=5.5, times=9)

    score = measure(build(session), "score")
    assert score["follows"] is None
    assert score["reading"] == (
        "Not enough data to compare: fewer than two bands have 10 applications."
    )


def test_young_and_later_applications_are_left_out(session):
    apply(session, score=8.5, times=2)
    # sent 9 days before now: it has not had its time yet
    apply(session, score=8.5, sent=NOW - dt.timedelta(days=9, hours=23))
    # sent after the period: not in this period's count
    apply(session, score=8.5, sent=dt.datetime(2026, 12, 14, 0, 30, tzinfo=dt.UTC))
    # sent long before the period: everything up to its end counts
    apply(session, score=8.5, sent=dt.datetime(2026, 9, 1, 9, tzinfo=dt.UTC))

    data = build(session)
    assert (data["sent"], data["young"]) == (3, 0)
    later = analytics_periods.Period(dt.date(2026, 12, 14), dt.date(2026, 12, 21))
    data = build(session, later)
    assert (data["sent"], data["young"]) == (4, 1)


def test_an_empty_database(session):
    data = build(session)
    assert data["sent"] == 0
    assert all(band["applications"] == 0 for one in data["measures"] for band in one["bands"])


def test_the_section_is_live_and_needs_no_period_before():
    keys = [section.key for section in analytics_reports.SECTIONS]
    assert keys.index("calibration") == keys.index("applications") + 1
    section = analytics_reports.SECTIONS[keys.index("calibration")]
    assert section.live and section.self_contained
    assert section.title == "Do the scores predict the answer"

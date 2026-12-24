"""Tests for job_radar.analytics.titles: the vacancies of a period counted by the role,
seniority and language of their titles, compared with the periods before
(docs/analytics.md#who-is-wanted).
"""

import datetime as dt

import job_radar.analytics.periods as analytics_periods
import job_radar.analytics.reports as analytics_reports
import job_radar.analytics.titles as analytics_titles
import job_radar.dedup as dedup
import job_radar.models as models

WEEK = analytics_periods.Period(dt.date(2026, 12, 7), dt.date(2026, 12, 14))
STATE = models.OpportunityState


def add(
    session,
    title: str,
    *,
    state: models.OpportunityState = STATE.NEW,
    rule: str | None = None,
    score: float | None = None,
    weeks_ago: int = 0,
    times: int = 1,
) -> None:
    created = dt.datetime(2026, 12, 8, 10, tzinfo=dt.UTC) - dt.timedelta(weeks=weeks_ago)
    for _ in range(times):
        session.add(
            models.Opportunity(
                title=title,
                company=dedup.get_or_create_company(session, "Acme"),
                state=state,
                auto_ignore_reason=rule,
                score=score,
                created_at=created,
            )
        )


def build(session) -> dict:
    session.commit()
    return analytics_titles.build(session, WEEK, dt.UTC)


def by_key(rows: list[dict]) -> dict[str, dict]:
    return {row["key"]: row for row in rows}


def test_roles_are_counted_over_everything_that_arrived(session):
    add(session, "Senior Backend Engineer (Python)", score=8.0)
    add(session, "Python Developer", state=STATE.APPLIED, score=7.0)
    add(session, "Backend Engineer", state=STATE.AUTO_IGNORE, rule="country: India (Pune)")
    add(session, "Backend Developer", state=STATE.AUTO_IGNORE, rule="company: rejected before")
    add(session, "AI Engineer", state=STATE.INTERESTED, score=6.0)
    add(session, "Chef de partie")
    # another week: not of this period
    add(session, "Data Engineer", weeks_ago=-1)

    data = build(session)
    assert data["total"] == 6
    # one was dropped for its location; the company rule is not a location or format rule
    assert data["passed"] == 5
    roles = by_key(data["roles"])
    assert [row["key"] for row in data["roles"]] == ["backend", "ml_ai", "other"]
    assert roles["backend"] | {"share_before": None, "share_average": None} == {
        "key": "backend",
        "label": "Backend",
        "count": 4,
        "share": 66.7,
        "share_before": None,
        "share_average": None,
        "rising": False,
        "passed": 3,
        "went_on": 1,
        "score": 7.5,
    }
    assert roles["ml_ai"]["went_on"] == 1 and roles["ml_ai"]["score"] == 6.0
    assert roles["other"]["score"] is None
    assert data["other_count"] == 1 and [row["title"] for row in data["other"]] == [
        "Chef de partie"
    ]
    assert data["compared"] == 0 and data["words"] == []


def test_seniority_and_language(session):
    add(session, "Senior Python Developer", times=2)
    add(session, "Junior Go Developer")
    add(session, "Staff Software Engineer")
    add(session, "Backend Engineer")

    data = build(session)
    levels = [(row["key"], row["count"]) for row in data["seniority"]]
    # from the lowest to the highest, the titles that do not say last
    assert levels == [("junior", 1), ("senior", 2), ("staff", 1), ("none", 1)]
    assert by_key(data["seniority"])["none"]["label"] == "Not stated"
    languages = [(row["key"], row["count"], row["share"]) for row in data["languages"]]
    assert languages == [("Python", 2, 40.0), ("Go", 1, 20.0), ("none", 2, 40.0)]


def test_shares_are_compared_with_the_periods_before(session):
    add(session, "Backend Engineer", times=6)
    add(session, "Forward Deployed Engineer", times=4)
    add(session, "Backend Engineer", weeks_ago=1, times=9)
    add(session, "Forward Deployed Engineer", weeks_ago=1)
    add(session, "Backend Engineer", weeks_ago=2, times=10)
    # too long ago to count: the average is over the four periods before
    add(session, "Forward Deployed Engineer", weeks_ago=5, times=50)

    data = build(session)
    assert data["compared"] == 2
    roles = by_key(data["roles"])
    assert roles["forward_deployed"]["share"] == 40.0
    assert roles["forward_deployed"]["share_before"] == 10.0
    # (10% + 0%) / 2
    assert roles["forward_deployed"]["share_average"] == 5.0
    assert roles["forward_deployed"]["rising"] is True
    assert roles["backend"]["share_before"] == 90.0 and roles["backend"]["rising"] is False
    words = by_key(data["words"])
    assert set(words) == {"forward", "deployed"}
    assert words["forward"]["count"] == 4 and words["forward"]["share_average"] == 5.0


def test_a_few_vacancies_are_not_a_trend(session):
    add(session, "Backend Engineer", times=8)
    add(session, "Rust Developer", times=2)
    add(session, "Backend Engineer", weeks_ago=1, times=10)

    data = build(session)
    assert data["words"] == []
    assert not any(row["rising"] for row in data["languages"])


def test_words_of_a_title():
    assert analytics_titles.words(
        "Senior Backend Engineer, AI/ML Platform (C++, Node.js) 100%"
    ) == {
        "backend",
        "ai/ml",
        "platform",
        "c++",
        "node.js",
    }
    assert analytics_titles.words("Старший разработчик Python") == {"python"}


def test_an_empty_period(session):
    data = build(session)
    assert data == {
        "total": 0,
        "passed": 0,
        "roles": [],
        "seniority": [],
        "languages": [],
        "words": [],
        "other": [],
        "other_count": 0,
        "compared": 0,
    }


def test_a_run_of_days_that_is_no_period_has_nothing_to_compare_with(session):
    add(session, "Backend Engineer")
    session.commit()
    days = analytics_periods.Period(dt.date(2026, 12, 8), dt.date(2026, 12, 10))
    data = analytics_titles.build(session, days, dt.UTC)
    assert data["total"] == 1 and data["compared"] == 0


def test_the_section_is_live(session):
    section = next(s for s in analytics_reports.SECTIONS if s.key == "titles")
    assert section.live and section.title == "Who is wanted"
    assert "titles" not in analytics_reports.build(session, WEEK, tz=dt.UTC)

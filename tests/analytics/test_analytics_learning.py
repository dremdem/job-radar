"""Tests for job_radar.analytics.learning: the technologies the profile lacks, ranked by
demand, trend, the vacancies they would unlock and the profile level
(docs/analytics.md#what-to-learn).
"""

import datetime as dt

import mention_fakes

import job_radar.analytics.learning as analytics_learning
import job_radar.analytics.periods as analytics_periods
import job_radar.analytics.reports as analytics_reports
import job_radar.models as models
import job_radar.profile.stack as profile_stack

WEEK = analytics_periods.Period(dt.date(2026, 12, 7), dt.date(2026, 12, 14))
REQUIRED = "required"
NICE = "nice_to_have"
PROFILE = profile_stack.Profile(known=["Python"], learnable=["Kafka"], blockers=["Java"])
AUTO_IGNORE = models.OpportunityState.AUTO_IGNORE
add = mention_fakes.add


def build(session, profile: profile_stack.Profile | None = PROFILE) -> dict:
    session.commit()
    return analytics_learning.build(session, WEEK, dt.UTC, profile=profile)


def by_name(rows: list[dict]) -> dict[str, dict]:
    return {row["name"]: row for row in rows}


def test_the_ranking_joins_demand_unlocks_and_the_profile_level(session):
    add(session, "Backend Engineer", {"Python": REQUIRED, "Kafka": REQUIRED}, times=4)
    add(session, "Backend Engineer", {"Python": REQUIRED, "Java": REQUIRED}, times=3)
    add(session, "Backend Engineer", {"Python": REQUIRED, "Rust": REQUIRED, "Go": REQUIRED})
    add(session, "Backend Engineer", {"Python": REQUIRED, "Rust": REQUIRED, "Go": REQUIRED})
    add(session, "Backend Engineer", {"Python": None, "Rust": NICE})
    # no description: nothing to rank by
    add(session, "Backend Engineer", None)

    data = build(session)
    assert data["total"] == 10 and data["profile"] is True
    # Python is known: it is never advice
    assert [row["name"] for row in data["rows"]] == ["Kafka", "Java", "Rust", "Go"]
    assert data["rows"][0] == {
        "name": "Kafka",
        "category": "messaging",
        "level": "learnable",
        "place": 1,
        "count": 4,
        "share": 40.0,
        "required": 4,
        "rising": False,
        "falling": False,
        "unlock": 4,
        "unlock_share": 40.0,
        # (40 + 2 x 40) x 1 x 1
        "points": 120.0,
    }
    rows = by_name(data["rows"])
    # a blocker: (30 + 2 x 30) x 0.4
    assert (rows["Java"]["unlock"], rows["Java"]["points"]) == (3, 36.0)
    # not listed in the profile: 30 x 0.8; alone it unlocks nothing, Go is missing too
    assert (rows["Rust"]["unlock"], rows["Rust"]["points"]) == (0, 24.0)
    assert rows["Go"]["points"] == 16.0
    assert data["top"] == ["Kafka", "Java", "Rust", "Go"]
    assert data["best"] == ["Kafka", "Java", "Go"] and data["best_unlocks"] == 7


def test_what_stands_in_the_way_of_a_vacancy(session):
    add(session, "Backend Engineer", {"Python": REQUIRED, "Kafka": REQUIRED})
    # a nice-to-have, a soft skill and a named technology do not stand in the way
    add(
        session,
        "Backend Engineer",
        {"Kafka": REQUIRED, "Rust": NICE, "Communication": REQUIRED, "Go": None},
    )
    # dropped for another reason than the location or the format: still one step away
    add(
        session,
        "Backend Engineer",
        {"Kafka": REQUIRED},
        state=AUTO_IGNORE,
        rule="company: rejected before",
    )
    # out of reach whatever is learned
    add(
        session,
        "Backend Engineer",
        {"Kafka": REQUIRED},
        state=AUTO_IGNORE,
        rule="country: India (Pune)",
        times=2,
    )

    kafka = by_name(build(session)["rows"])["Kafka"]
    assert (kafka["count"], kafka["unlock"], kafka["unlock_share"]) == (5, 3, 60.0)


def test_the_trend_moves_the_points(session):
    add(session, "Backend Engineer", ["Python", "Rust"], times=4)
    add(session, "Backend Engineer", ["Python", "Kafka"], times=2)
    add(session, "Backend Engineer", ["Python"], times=4)
    for week in (1, 2):
        add(session, "Backend Engineer", ["Python", "Kafka"], weeks_ago=week, times=6)
        add(session, "Backend Engineer", ["Python"], weeks_ago=week, times=4)

    rows = by_name(build(session)["rows"])
    # rising and not listed: 40 x 1.25 x 0.8
    assert rows["Rust"]["rising"] is True and rows["Rust"]["points"] == 40.0
    # falling and learnable: 20 x 0.75 x 1
    assert rows["Kafka"]["falling"] is True and rows["Kafka"]["points"] == 15.0
    assert [row["name"] for row in build(session)["rows"]] == ["Rust", "Kafka"]


def test_only_the_first_ten_are_listed(session, monkeypatch):
    monkeypatch.setattr(analytics_learning, "LISTED", 2)
    monkeypatch.setattr(analytics_learning, "TOP", 1)
    add(session, "Backend Engineer", ["Rust", "Go", "Kafka"], times=2)
    add(session, "Backend Engineer", ["Rust", "Go"])
    add(session, "Backend Engineer", ["Rust"])

    data = build(session)
    assert [(row["name"], row["place"]) for row in data["rows"]] == [("Rust", 1), ("Go", 2)]
    assert data["top"] == ["Rust"]


def test_without_a_profile_everything_is_ranked(session):
    add(session, "Backend Engineer", {"Python": REQUIRED, "Kafka": REQUIRED}, times=3)

    data = build(session, profile=None)
    assert data["profile"] is False
    rows = by_name(data["rows"])
    assert set(rows) == {"Python", "Kafka"} and rows["Python"]["level"] == "unknown"
    # each vacancy lacks two technologies: none is one step away
    assert rows["Python"]["unlock"] == 0


def test_an_empty_period(session):
    data = build(session)
    assert data["total"] == 0 and data["rows"] == [] and data["top"] == []
    assert data["best"] == [] and data["best_unlocks"] == 0


def test_the_section_is_live_and_comes_after_the_technologies():
    keys = [section.key for section in analytics_reports.SECTIONS]
    assert keys.index("learning") == keys.index("technologies") + 1
    section = analytics_reports.SECTIONS[keys.index("learning")]
    assert section.live and not section.self_contained and section.title == "What to learn"

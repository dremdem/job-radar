"""Tests for job_radar.analytics.technologies: the stored skill mentions of a period
counted per technology, by role, with the trend, the pairs and the list behind each
number (docs/analytics.md#technologies).
"""

import datetime as dt
import itertools

import job_radar.analytics.periods as analytics_periods
import job_radar.analytics.reports as analytics_reports
import job_radar.analytics.technologies as analytics_technologies
import job_radar.dedup as dedup
import job_radar.models as models
import job_radar.profile.stack as profile_stack

WEEK = analytics_periods.Period(dt.date(2026, 12, 7), dt.date(2026, 12, 14))
REQUIRED = "required"
NICE = "nice_to_have"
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
            created_at=created,
        )
        session.add(opportunity)
        session.flush()
        if named is not None:
            describe(session, opportunity, named)
    return opportunity


def build(session, **options) -> dict:
    session.commit()
    return analytics_technologies.build(session, WEEK, dt.UTC, **options)


def by_name(rows: list[dict]) -> dict[str, dict]:
    return {row["name"]: row for row in rows}


def test_counts_only_the_vacancies_with_a_description(session):
    add(session, "Backend Engineer", {"Python": REQUIRED, "Kafka": NICE, "Communication": None})
    add(session, "Backend Engineer", {"Python": REQUIRED, "Kafka": REQUIRED})
    add(session, "Backend Engineer", ["Python"])
    add(session, "Backend Engineer", [])
    # an alert mail with a title and nothing else
    add(session, "Backend Engineer", None)
    # another week
    add(session, "Backend Engineer", ["Rust"], weeks_ago=-1)

    data = build(session)
    assert (data["arrived"], data["total"]) == (5, 4)
    assert [row["name"] for row in data["rows"]] == ["Python", "Kafka", "Communication"]
    rows = by_name(data["rows"])
    assert rows["Python"] == {
        "name": "Python",
        "category": "language",
        "technology": True,
        "count": 3,
        "share": 75.0,
        "required": 2,
        "nice": 0,
        "share_before": None,
        "share_average": None,
        "rising": False,
        "falling": False,
        "rank": 1,
        "rank_before": None,
        "level": "unknown",
    }
    assert (rows["Kafka"]["count"], rows["Kafka"]["required"], rows["Kafka"]["nice"]) == (2, 1, 1)
    assert rows["Kafka"]["rank"] == 2 and rows["Kafka"]["category"] == "messaging"
    # a soft skill is listed apart: it has no place among the technologies
    assert rows["Communication"]["technology"] is False
    assert rows["Communication"]["rank"] is None
    assert data["compared"] == 0
    assert data["rising"] == data["falling"] == data["new_in_top"] == data["pairs"] == []


def test_technologies_with_the_same_count_share_a_place(session):
    add(session, "Backend Engineer", ["Python", "Go", "Rust"])
    add(session, "Backend Engineer", ["Python", "Go", "Rust"])
    add(session, "Backend Engineer", ["Python", "Kafka"])

    ranks = {row["name"]: row["rank"] for row in build(session)["rows"]}
    assert ranks == {"Python": 1, "Go": 2, "Rust": 2, "Kafka": 4}


def test_the_latest_description_speaks_for_a_vacancy(session):
    vacancy = add(session, "Backend Engineer", ["Java", "Python"])
    # the text changed, and another source showed the same vacancy
    describe(session, vacancy, {"Go": REQUIRED, "Python": None})

    data = build(session)
    assert data["total"] == 1
    rows = by_name(data["rows"])
    assert set(rows) == {"Go", "Python"}
    assert rows["Python"]["count"] == 1


def test_a_description_not_read_yet_does_not_speak(session):
    vacancy = add(session, "Backend Engineer", ["Python"])
    later = describe(session, vacancy, {})
    later.skills_version = None

    data = build(session)
    assert data["total"] == 1 and [row["name"] for row in data["rows"]] == ["Python"]


def test_one_answer_per_technology_the_most_trusted_source_wins(session):
    vacancy = add(session, "Backend Engineer", {"Kafka": None, "Java": REQUIRED, "Go": NICE})
    snapshot = session.query(models.JobSnapshot).one()
    # the local model: Java is another team's stack, Go is asked for as an alternative
    mention(session, snapshot, vacancy, {"Java": "not_needed", "Go": "alternative"}, "local")
    mention(session, snapshot, vacancy, {"Kafka": REQUIRED}, "claude")

    rows = by_name(build(session)["rows"])
    assert set(rows) == {"Kafka", "Go"}
    assert (rows["Kafka"]["count"], rows["Kafka"]["required"]) == (1, 1)
    # named, neither a requirement nor a nice-to-have
    assert (rows["Go"]["count"], rows["Go"]["required"], rows["Go"]["nice"]) == (1, 0, 0)


def test_a_role_narrows_the_section(session):
    add(session, "Senior Backend Engineer", ["Python", "PostgreSQL"], times=3)
    add(session, "Data Engineer", ["Python", "Spark"], times=2)
    add(session, "Data Engineer", None)
    add(session, "Chef de partie", [])

    data = build(session)
    assert data["role"] is None and data["total"] == 6
    assert [(role["key"], role["label"], role["count"]) for role in data["roles"]] == [
        ("backend", "Backend", 3),
        ("data_engineer", "Data Engineer", 2),
        ("other", "Other", 1),
    ]

    data = build(session, role="data_engineer")
    assert data["role"] == "data_engineer"
    assert (data["arrived"], data["total"]) == (3, 2)
    rows = by_name(data["rows"])
    assert set(rows) == {"Python", "Spark"} and rows["Spark"]["share"] == 100.0
    # the roles to choose from stay the same
    assert [role["key"] for role in data["roles"]] == ["backend", "data_engineer", "other"]


def test_the_trend_of_a_role_is_compared_with_the_same_role(session):
    add(session, "Data Engineer", ["Spark"], times=4)
    add(session, "Backend Engineer", ["Python"], times=6)
    add(session, "Data Engineer", ["Python"], weeks_ago=1, times=4)
    add(session, "Backend Engineer", ["Spark"], weeks_ago=1, times=6)

    spark = by_name(build(session, role="data_engineer")["rows"])["Spark"]
    assert (spark["share"], spark["share_before"], spark["rising"]) == (100.0, 0.0, True)


def test_rising_and_falling(session):
    add(session, "Backend Engineer", ["Python", "Rust"], times=4)
    add(session, "Backend Engineer", ["Python", "Kafka"], times=2)
    add(session, "Backend Engineer", ["Python"], times=4)
    for week in (1, 2):
        add(session, "Backend Engineer", ["Python", "Kafka", "Java"], weeks_ago=week, times=5)
        add(session, "Backend Engineer", ["Python", "Kafka", "Go"], weeks_ago=week)
        add(session, "Backend Engineer", ["Python"], weeks_ago=week, times=4)
    add(session, "Backend Engineer", ["Rust"], weeks_ago=1)
    # too long ago: the average is over the four periods before
    add(session, "Backend Engineer", ["Rust"], weeks_ago=5, times=30)

    data = build(session)
    assert data["compared"] == 2
    rows = by_name(data["rows"])
    # 40% against (1 of 11 + 0 of 10) / 2
    assert rows["Rust"]["share"] == 40.0 and rows["Rust"]["share_before"] == 9.1
    assert rows["Rust"]["share_average"] == 4.5 and rows["Rust"]["rising"] is True
    # 20% against about 57%
    assert rows["Kafka"]["falling"] is True and rows["Kafka"]["rising"] is False
    assert rows["Python"]["rising"] is False and rows["Python"]["falling"] is False
    assert [row["name"] for row in data["rising"]] == ["Rust"]
    # Java is gone and was on half of the vacancies; Go was on one in ten: no trend
    assert [(row["name"], row["count"]) for row in data["falling"]] == [("Java", 0), ("Kafka", 2)]
    assert "Java" not in rows and "Go" not in rows
    assert data["falling"][0]["share_average"] == 47.7


def test_a_soft_skill_is_never_a_trend(session):
    add(session, "Backend Engineer", ["Python", "Communication"], times=5)
    add(session, "Backend Engineer", ["Python"], weeks_ago=1, times=5)

    data = build(session)
    assert by_name(data["rows"])["Communication"]["rising"] is True
    assert data["rising"] == []


def test_new_in_the_top(session, monkeypatch):
    monkeypatch.setattr(analytics_technologies, "TOP", 2)
    add(session, "Backend Engineer", ["Python", "Go", "Rust"], times=3)
    add(session, "Backend Engineer", ["Python", "Go"])
    add(session, "Backend Engineer", ["Python"])
    add(session, "Backend Engineer", ["Python", "Rust"], weeks_ago=1, times=4)
    add(session, "Backend Engineer", ["Python", "Go"], weeks_ago=1)

    data = build(session)
    rows = by_name(data["rows"])
    assert (rows["Go"]["rank"], rows["Go"]["rank_before"]) == (2, 3)
    assert (rows["Rust"]["rank"], rows["Rust"]["rank_before"]) == (3, 2)
    assert data["new_in_top"] == ["Go"]


def test_nothing_is_new_in_the_top_without_a_period_before(session, monkeypatch):
    monkeypatch.setattr(analytics_technologies, "TOP", 2)
    add(session, "Backend Engineer", ["Python", "Go"], times=3)

    assert build(session)["new_in_top"] == []


def test_pairs_that_go_together(session):
    add(session, "Backend Engineer", ["Python", "FastAPI", "PostgreSQL"], times=3)
    add(session, "Backend Engineer", ["Python", "Kubernetes", "Terraform"], times=2)
    add(session, "Backend Engineer", ["Python", "Teamwork", "Redis"], times=3)

    data = build(session)
    # Python is in every description, FastAPI is a Python framework, Teamwork is no
    # technology, Kubernetes with Terraform is on two vacancies
    assert data["pairs"] == [{"a": "FastAPI", "b": "PostgreSQL", "count": 3, "share": 37.5}]


def test_a_technology_and_its_parent_are_not_a_pair(session):
    add(session, "Backend Engineer", ["Python", "Django", "Redis"], times=3)
    add(session, "Backend Engineer", ["Go"], times=5)

    pairs = [(pair["a"], pair["b"]) for pair in build(session)["pairs"]]
    assert pairs == [("Django", "Redis"), ("Python", "Redis")]


def test_the_level_comes_from_the_profile(session):
    add(session, "Backend Engineer", ["Python", "PostgreSQL", "Kafka", "Java", "Rust"])
    profile = profile_stack.Profile(
        known=["python", "Postgres"], learnable=["Kafka"], blockers=["Java"]
    )

    rows = by_name(build(session, profile=profile)["rows"])
    assert {name: row["level"] for name, row in rows.items()} == {
        "Python": "known",
        # the profile calls it by another name of the dictionary
        "PostgreSQL": "known",
        "Kafka": "learnable",
        "Java": "blocker",
        "Rust": "unknown",
    }


def test_the_vacancies_behind_a_number(session):
    first = add(session, "Backend Engineer", {"Kafka": REQUIRED, "Go": None})
    second = add(session, "Data Engineer", {"Kafka": NICE})
    third = add(session, "Backend Engineer", {"Kafka": None})
    add(session, "Backend Engineer", ["Python"])
    add(session, "Backend Engineer", ["Kafka"], weeks_ago=1)
    session.commit()

    def listed(**options) -> list[tuple[int, str | None]]:
        found = analytics_technologies.listing(session, WEEK, "Kafka", dt.UTC, **options)
        return [(vacancy.id, requirement) for vacancy, requirement in found]

    # newest first; with the same moment, the one stored last
    assert listed() == [(third.id, None), (second.id, NICE), (first.id, REQUIRED)]
    assert listed(requirement=REQUIRED) == [(first.id, REQUIRED)]
    assert listed(requirement=NICE) == [(second.id, NICE)]
    assert listed(role="backend") == [(third.id, None), (first.id, REQUIRED)]
    assert listed(other="Go") == [(first.id, REQUIRED)]
    assert listed(other="Rust") == []


def test_an_empty_period(session):
    data = build(session)
    assert (data["arrived"], data["total"]) == (0, 0)
    assert data["rows"] == [] and data["roles"] == []


def test_the_section_is_live_and_comes_after_the_titles():
    keys = [section.key for section in analytics_reports.SECTIONS]
    assert keys.index("technologies") == keys.index("titles") + 1
    section = analytics_reports.SECTIONS[keys.index("technologies")]
    assert section.live and section.title == "Technologies"

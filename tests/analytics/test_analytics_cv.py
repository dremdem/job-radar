"""Tests for job_radar.analytics.cv: what the vacancies of a period ask for and the text
of the CV lacks, Claude's keywords, and what the CV names that the period hardly asks
(docs/analytics.md#your-cv-against-the-market). Every CV here is invented.
"""

import datetime as dt

import job_radar.analytics.cv as analytics_cv
import job_radar.analytics.periods as analytics_periods
import job_radar.analytics.reports as analytics_reports
import job_radar.models as models
import job_radar.profile.cv as profile_cv
import job_radar.profile.stack as profile_stack
import tests.helpers.mention_fakes as mention_fakes

WEEK = analytics_periods.Period(dt.date(2026, 12, 7), dt.date(2026, 12, 14))
TEXT = "# Alex\n\nPython developer: FastAPI, Postgres and Docker. Some COBOL long ago.\n"
PROFILE = profile_stack.Profile(
    known=["Python", "PostgreSQL", "Redis", "CI/CD"], learnable=["Kafka"], blockers=["Java"]
)


def cv(text: str = TEXT) -> profile_cv.Cv:
    moment = dt.datetime(2026, 12, 1, tzinfo=dt.UTC)
    return profile_cv.Cv(profile_cv.pathlib.Path("cv.md"), text, "abc123abc123", moment)


def build(session, **kwargs):
    kwargs.setdefault("profile", PROFILE)
    kwargs.setdefault("cv", cv())
    return analytics_cv.build(session, WEEK, dt.UTC, **kwargs)


def analyse(session, opportunity: models.Opportunity, keywords: list[str], state="done") -> None:
    session.add(
        models.ClaudeAnalysis(
            opportunity_id=opportunity.id,
            state=state,
            model="sonnet",
            prompt_version="1",
            result={"verdict": "apply", "match": 70, "cv_keywords": keywords},
        )
    )


def names(rows) -> list[str]:
    return [row["name"] for row in rows]


def test_nothing_without_a_cv(session):
    mention_fakes.add(session, "Backend Engineer", ["Python", "Redis"], times=3)
    data = analytics_cv.build(session, WEEK, dt.UTC, profile=PROFILE, cv=None)
    assert data == {"cv": False}


def test_an_empty_period(session):
    data = build(session)
    assert data["cv"] and data["digest"] == "abc123abc123" and data["total"] == 0
    assert data["easy"] == data["lacking"] == data["other"] == data["rare"] == []
    assert data["keywords"] == [] and data["analysed"] == 0
    assert data["coverage"] == {"named": 0, "of": 0}


def test_what_is_asked_and_not_in_the_cv_is_split_by_the_profile(session):
    # 10 described vacancies
    mention_fakes.add(
        session,
        "Backend Engineer",
        {"Python": "required", "Redis": "required", "Kafka": None, "Go": "required"},
        times=4,
    )
    mention_fakes.add(session, "Backend Engineer", ["PostgreSQL", "Redis", "Kafka"], times=3)
    mention_fakes.add(session, "Backend Engineer", ["Java", "Terraform", "Docker"], times=3)
    session.commit()
    data = build(session)
    assert data["total"] == 10
    # known in the profile, the CV never says it
    assert names(data["easy"]) == ["Redis"]
    redis = data["easy"][0]
    assert (redis["count"], redis["share"], redis["required"]) == (7, 70.0, 4)
    # not known: by count, with the level of the profile
    assert [(row["name"], row["level"]) for row in data["lacking"]] == [
        ("Kafka", "learnable"),
        ("Go", "unknown"),
        ("Terraform", "unknown"),
    ]
    # Java is a blocker: left out and counted
    assert data["blockers"] == 1
    # what the CV names is in no list: Python, PostgreSQL (as Postgres), Docker
    listed = names(data["easy"]) + names(data["lacking"])
    assert not {"Python", "PostgreSQL", "Docker"} & set(listed)


def test_an_entry_needs_three_vacancies_and_a_list_has_ten_rows(session):
    mention_fakes.add(session, "Backend Engineer", ["Kafka"], times=2)
    technologies = ["Go", "Rust", "Scala", "Kotlin", "Ruby", "PHP", "Elixir", "Swift"]
    mention_fakes.add(session, "Backend Engineer", [*technologies, "Vue", "Angular"], times=3)
    mention_fakes.add(session, "Backend Engineer", ["Helm", "Go"], times=3)
    session.commit()
    data = build(session)
    lacking = names(data["lacking"])
    assert "Kafka" not in lacking
    assert len(lacking) == analytics_cv.LISTED == 10
    # the most asked first, then by name; Vue is the eleventh
    assert lacking[0] == "Go" and "Vue" not in lacking and data["lacking_more"] == 1


def test_practices_soft_skills_and_domains_are_a_line_of_their_own(session):
    mention_fakes.add(session, "Backend Engineer", ["Agile", "CI/CD", "Kafka"], times=3)
    session.commit()
    data = build(session)
    # CI/CD is known in the profile: an easy fix whatever its category
    assert names(data["easy"]) == ["CI/CD"]
    assert names(data["other"]) == ["Agile"]
    assert names(data["lacking"]) == ["Kafka"]


def test_coverage_of_the_most_asked_technologies(session):
    mention_fakes.add(session, "Backend Engineer", ["Python", "Docker", "Go", "Agile"], times=3)
    mention_fakes.add(session, "Backend Engineer", ["Python", "Kafka"], times=1)
    session.commit()
    data = build(session)
    # four technologies were asked; the CV names Python and Docker
    assert data["coverage"] == {"named": 2, "of": 4}


def test_coverage_looks_at_the_twenty_most_asked(session):
    asked = [skill.name for skill in profile_stack.profile_skills.DICTIONARY if skill.gap][:25]
    mention_fakes.add(session, "Backend Engineer", ["Python", *asked], times=1)
    mention_fakes.add(session, "Backend Engineer", ["Python"], times=1)
    session.commit()
    data = build(session)
    assert data["coverage"] == {"named": 1, "of": analytics_cv.TOP}


def test_claude_keywords_are_counted_per_vacancy_and_looked_up_in_the_cv(session):
    first = mention_fakes.add(session, "Backend Engineer", ["Python"])
    second = mention_fakes.add(session, "Backend Engineer", ["Python"])
    third = mention_fakes.add(session, "Backend Engineer", None)
    analyse(session, first, ["event-driven", "Postgres", "Kafka", "FastAPI"])
    analyse(session, second, ["Event-Driven", "PostgreSQL", "kafka", "mentoring"])
    analyse(session, third, ["Event-driven", "event-driven", "mentoring"])
    session.commit()
    data = build(session)
    assert data["analysed"] == 3
    # not in the CV, from two vacancies or more; a dictionary entry under its own name,
    # another keyword as it was written most often
    assert [(row["keyword"], row["count"]) for row in data["keywords"]] == [
        ("event-driven", 3),
        ("Kafka", 2),
        ("Mentoring", 2),
    ]
    # PostgreSQL came twice and the CV has it (as Postgres); FastAPI came once
    assert data["keywords_in_cv"] == 1


def test_the_latest_finished_analysis_speaks_for_a_vacancy(session):
    vacancy = mention_fakes.add(session, "Backend Engineer", ["Python"])
    other = mention_fakes.add(session, "Backend Engineer", ["Python"])
    analyse(session, vacancy, ["Kafka"])
    analyse(session, vacancy, ["Airflow"])
    analyse(session, vacancy, ["Spark"], state="failed")
    analyse(session, other, ["Airflow"])
    # an analysis of a vacancy of another period is not counted
    earlier = mention_fakes.add(session, "Backend Engineer", ["Python"], weeks_ago=1)
    analyse(session, earlier, ["Airflow", "Kafka"])
    session.commit()
    data = build(session)
    assert data["analysed"] == 2
    assert [(row["keyword"], row["count"]) for row in data["keywords"]] == [("Airflow", 2)]


def test_what_the_cv_names_and_the_period_hardly_asks(session):
    # 100 described vacancies: Python everywhere, Docker in 1, FastAPI in 2, PostgreSQL in 0
    mention_fakes.add(session, "Backend Engineer", ["Python"], times=97)
    mention_fakes.add(session, "Backend Engineer", ["Python", "Docker", "FastAPI"], times=1)
    mention_fakes.add(session, "Backend Engineer", ["Python", "FastAPI"], times=1)
    mention_fakes.add(session, "Backend Engineer", ["Python", "Agile"], times=1)
    session.commit()
    data = build(session)
    # under 2%, the least asked first; COBOL is not in the dictionary, so it is not known
    # to be a technology and is not listed
    assert [(row["name"], row["count"], row["share"]) for row in data["rare"]] == [
        ("PostgreSQL", 0, 0.0),
        ("Docker", 1, 1.0),
    ]
    assert data["named"] == 4


def test_without_a_profile_nothing_is_an_easy_fix(session):
    mention_fakes.add(session, "Backend Engineer", ["Redis", "Java"], times=3)
    session.commit()
    data = analytics_cv.build(session, WEEK, dt.UTC, profile=profile_stack.Profile(), cv=cv())
    assert data["easy"] == [] and names(data["lacking"]) == ["Java", "Redis"]
    assert data["blockers"] == 0


def test_the_section_is_live_and_reads_the_cv_of_the_settings(session, cv_path, profile_path):
    section = next(one for one in analytics_reports.SECTIONS if one.key == "cv")
    assert section.live and section.self_contained
    assert analytics_reports.SECTIONS[-1] is section
    mention_fakes.add(session, "Backend Engineer", ["Redis"], times=3)
    session.commit()
    # no file yet
    assert section.build(session, WEEK, dt.UTC) == {"cv": False}
    cv_path.write_text(TEXT)
    profile_path.write_text("known: [Redis]\n")
    data = section.build(session, WEEK, dt.UTC)
    assert data["digest"] == profile_cv.load(cv_path).digest
    assert names(data["easy"]) == ["Redis"]
    # an edit of the file shows at the next count
    cv_path.write_text(TEXT + "Redis too.\n")
    assert section.build(session, WEEK, dt.UTC)["easy"] == []

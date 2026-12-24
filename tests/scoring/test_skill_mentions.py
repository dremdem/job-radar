"""Tests for job_radar.scoring.skills: which dictionary entries a description names, what
its sections say about the need, and the rows stored per snapshot (docs/skills.md#mentions).
"""

import ai_analysis_fakes
import pytest

import job_radar.dedup as dedup
import job_radar.models as models
import job_radar.profile.skills as profile_skills
import job_radar.scoring.skills as scoring_skills

ENGLISH = """Senior Backend Engineer

About Acme
Acme is a fintech startup. Our platform runs on AWS and we use Kafka everywhere.

What You'll Do
• Build services in Python and FastAPI
• Own our PostgreSQL schema

Requirements
• 5+ years of Python
• Strong SQL; experience with Docker and Kubernetes
• Go is a plus

Nice to have
• Experience with Kafka
• Experience with Terraform

Benefits
• Budget for AWS certification
• A team that loves Rust
"""

RUSSIAN = """Python-разработчик

О компании
Мы делаем платежи для маркетплейсов, внутри у нас Kafka и ClickHouse.

Требования:
• Python 3, asyncio
• PostgreSQL

Будет плюсом:
• Опыт с Kubernetes

Мы предлагаем:
• Курсы по Go
"""  # noqa: RUF001


def found(text: str) -> dict[str, str | None]:
    return {mention.skill: mention.requirement for mention in scoring_skills.extract(text)}


def kinds(text: str) -> list[tuple[str, str]]:
    """(kind, first line) of every section."""
    return [
        (part.kind, text[part.start : part.end].strip().split("\n")[0])
        for part in scoring_skills.sections(text)
    ]


def test_sections_of_a_description():
    assert kinds(ENGLISH) == [
        ("other", "Senior Backend Engineer"),
        ("about", "About Acme"),
        ("other", "What You'll Do"),
        ("required", "Requirements"),
        ("nice_to_have", "Nice to have"),
        ("offer", "Benefits"),
    ]


def test_requirement_comes_from_the_section():
    skills = found(ENGLISH)
    assert skills["Python"] == "required"
    assert skills["SQL"] == skills["Docker"] == skills["Kubernetes"] == "required"
    assert skills["Terraform"] == "nice_to_have"
    # named where the work is described: asked for, how strongly is not said
    assert skills["FastAPI"] is None and skills["PostgreSQL"] is None


def test_a_sentence_can_say_it_is_optional():
    assert found(ENGLISH)["Go"] == "nice_to_have"


def test_what_the_company_offers_and_says_about_itself_is_not_read():
    skills = found(ENGLISH)
    assert "Rust" not in skills and "AWS" not in skills
    # only under "Nice to have": the company's own stack in "About" does not count
    assert skills["Kafka"] == "nice_to_have"
    # the domain is what "About" is read for
    assert "Fintech" in skills


def test_the_strongest_statement_wins():
    text = "Requirements\n• Python\n\nNice to have\n• Python for data work\n"
    assert found(text) == {"Python": "required"}


def test_russian_headings():
    skills = found(RUSSIAN)
    assert skills["Python"] == skills["asyncio"] == skills["PostgreSQL"] == "required"
    assert skills["Kubernetes"] == "nice_to_have"
    assert "Go" not in skills and "Kafka" not in skills and "ClickHouse" not in skills
    # the domain is taken from what the company says about itself
    assert "E-commerce" in skills


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # an inline heading covers its line and the list under it, and no more
        (
            "Location: Remote\nSalary: $150k\nStack: Python, Django\n",
            {"Python": None, "Django": None},
        ),
        ("Nice to have: Kafka, Terraform\nWe write Go.\n", {"Kafka": "nice_to_have", "Go": None}),
        (
            "Requirements\n• Python\nBonus points: experience with\n• Redis\n• Kafka\n",
            {"Python": "required", "Redis": "nice_to_have", "Kafka": "nice_to_have"},
        ),
        # a list that lost its line break
        (
            "Core Skills\u2022 Python\n\u2022 SQL\nNice to Have\u2022 Airflow\n",
            {"Python": "required", "SQL": "required", "Airflow": "nice_to_have"},
        ),
        # no headings at all: the sentence decides
        ("You must know Python. Docker is used daily.", {"Python": "required", "Docker": None}),
        # both in one sentence: it is not taken apart, so nothing is claimed
        ("Знание Python обязательно, Redis будет плюсом.", {"Python": None, "Redis": None}),
        ("Kafka, RabbitMQ or SQS is a plus.", {"Kafka": "nice_to_have", "SQS": "nice_to_have"}),
    ],
)
def test_headings_on_one_line(text, expected):
    skills = found(text)
    for name, requirement in expected.items():
        assert skills.get(name, "missing") == requirement, name


def test_a_list_item_is_not_a_heading():
    text = "Requirements\n• Experience\n• Python\n• Benefits administration with SQL\n"
    assert kinds(text) == [("required", "Requirements")]
    assert found(text)["SQL"] == "required"


def test_an_unknown_heading_ends_the_part_that_is_not_read():
    text = (
        "About us\nWe run on Kafka.\n\nResponsibilities\n• Build APIs in Python\n\n"
        "Benefits\n• Health insurance\n\nOur Tech Stack\n• Django\n"
    )
    assert found(text) == {"Python": None, "Django": None}


def test_benefits_without_bullets_stay_benefits():
    text = (
        "What we offer:\nInteresting projects\n15 paid vacation days per year\n"
        "A budget for AWS certification and conferences, paid by the company every single year\n"
        "Long-term project\nCourses on Rust and Go for everyone who wants to learn them at work\n"
    )
    assert found(text) == {}


def test_headings_with_a_typographic_apostrophe_and_expectations():
    assert found("What You\u2019ll Bring\n• Python\n") == {"Python": "required"}
    assert found("What we expect from you:\nStrong Python.\nSome Go.\n") == {
        "Python": "required",
        "Go": "required",
    }


def test_a_short_line_among_benefits_is_not_a_heading():
    text = "Benefits\nCompetitive salary\nRemote work\nBudget for Python courses\n"
    assert found(text) == {}


def test_mentions_come_in_the_order_of_the_dictionary():
    names = [mention.skill for mention in scoring_skills.extract("Kafka, Django and Python.")]
    order = [skill.name for skill in profile_skills.DICTIONARY]
    assert names == sorted(names, key=order.index) and set(names) == {"Kafka", "Django", "Python"}


def test_empty_text():
    assert scoring_skills.extract("") == []
    assert scoring_skills.sections("") == []


# --- stored mentions ---


def snapshot_of(session, opportunity) -> models.JobSnapshot:
    return (
        session.query(models.JobSnapshot)
        .join(models.SourceRecord)
        .filter(models.SourceRecord.opportunity_id == opportunity.id)
        .one()
    )


def rows(session, **where) -> dict[tuple[str, str], str | None]:
    query = session.query(models.OpportunitySkill).filter_by(**where)
    return {(row.skill, row.source): row.requirement for row in query}


def test_store_pending_writes_the_mentions_of_every_snapshot_once(session):
    vacancy = ai_analysis_fakes.add_vacancy(session, text=ENGLISH)
    ai_analysis_fakes.add_vacancy(session, title="No description", text=None)
    other = ai_analysis_fakes.add_vacancy(
        session, title="Go Developer", text="We write Go and gRPC services."
    )

    stats = scoring_skills.store_pending(session)
    assert (stats.snapshots, stats.left) == (2, 0)
    stored = rows(session, opportunity_id=vacancy.id)
    assert stored[("Python", "regex")] == "required"
    assert stored[("Terraform", "regex")] == "nice_to_have"
    assert stored[("FastAPI", "regex")] is None
    assert rows(session, opportunity_id=other.id) == {
        ("Go", "regex"): None,
        ("gRPC", "regex"): None,
    }
    assert stats.mentions == session.query(models.OpportunitySkill).count()
    assert snapshot_of(session, vacancy).skills_version == profile_skills.VERSION

    again = scoring_skills.store_pending(session)
    assert (again.snapshots, again.mentions) == (0, 0)


def test_a_snapshot_is_read_again_when_the_dictionary_changes(session, monkeypatch):
    vacancy = ai_analysis_fakes.add_vacancy(session, text="Python and Kafka.")
    scoring_skills.store_pending(session)
    before = session.query(models.OpportunitySkill).count()

    monkeypatch.setattr(profile_skills, "VERSION", "another")
    stats = scoring_skills.store_pending(session)
    assert stats.snapshots == 1
    # replaced, not added twice
    assert session.query(models.OpportunitySkill).count() == before
    assert snapshot_of(session, vacancy).skills_version == "another"


def test_the_local_model_answer_is_stored_beside_the_text(session):
    vacancy = ai_analysis_fakes.add_vacancy(session, text="Kafka or RabbitMQ. Some Kubernetes.")
    scoring_skills.store_pending(session)
    snapshot = snapshot_of(session, vacancy)
    session.add(
        models.DescriptionAnalysis(
            snapshot_id=snapshot.id,
            opportunity_id=vacancy.id,
            model="fake:1b",
            stack=[
                {"skill": "Kafka", "status": "alternative", "quote": "Kafka or RabbitMQ"},
                {"skill": "Kubernetes", "status": "not_needed", "quote": "Some Kubernetes"},
                {"skill": "Not in the dictionary", "status": "required", "quote": ""},
                {"skill": "Docker", "status": "no idea", "quote": ""},
            ],
        )
    )
    session.commit()

    # the answer came after the first run: the snapshot is due again
    stats = scoring_skills.store_pending(session)
    assert stats.snapshots == 1
    stored = rows(session, snapshot_id=snapshot.id)
    assert stored[("Kafka", "local")] == "alternative"
    assert stored[("Kubernetes", "local")] == "not_needed"
    assert stored[("Kafka", "regex")] is None and ("RabbitMQ", "regex") in stored
    assert {source for _, source in stored} == {"regex", "local"}
    assert len([key for key in stored if key[1] == "local"]) == 2
    assert snapshot.skills_version == profile_skills.VERSION + "+local"
    assert scoring_skills.store_pending(session).snapshots == 0

    # one answer per skill: the model's where it was asked
    answer = scoring_skills.resolved(session.query(models.OpportunitySkill).all())
    assert answer == {"Kafka": "alternative", "Kubernetes": "not_needed", "RabbitMQ": None}


def test_an_analysis_without_a_stack_check_changes_nothing(session):
    vacancy = ai_analysis_fakes.add_vacancy(session, text="Python.")
    scoring_skills.store_pending(session)
    session.add(
        models.DescriptionAnalysis(
            snapshot_id=snapshot_of(session, vacancy).id,
            opportunity_id=vacancy.id,
            model="fake:1b",
            stack=None,
        )
    )
    session.commit()
    assert scoring_skills.store_pending(session).snapshots == 0


def test_limit_takes_the_newest_snapshots_first(session):
    old = ai_analysis_fakes.add_vacancy(session, title="Old", text="Python.")
    new = ai_analysis_fakes.add_vacancy(session, title="New", text="Go.")

    stats = scoring_skills.store_pending(session, limit=1)
    assert (stats.snapshots, stats.left) == (1, 1)
    assert rows(session, opportunity_id=new.id) and not rows(session, opportunity_id=old.id)

    stats = scoring_skills.store_pending(session, limit=1)
    assert (stats.snapshots, stats.left) == (1, 0)
    assert rows(session, opportunity_id=old.id)


def test_everything_reads_all_snapshots_again(session):
    ai_analysis_fakes.add_vacancy(session, text="Python.")
    scoring_skills.store_pending(session)
    stats = scoring_skills.store_pending(session, everything=True)
    assert stats.snapshots == 1
    assert session.query(models.OpportunitySkill).count() == 1


def test_merged_vacancies_keep_their_mentions(session):
    keep = ai_analysis_fakes.add_vacancy(session, title="Keep", text="Python.")
    dup = ai_analysis_fakes.add_vacancy(session, title="Dup", text="Go.")
    scoring_skills.store_pending(session)

    dedup.merge_opportunities(session, keep, dup)
    session.commit()
    assert {skill for skill, _ in rows(session, opportunity_id=keep.id)} == {"Python", "Go"}


# --- what Claude said ---


def claude_analysis(session, opportunity, gaps, state="done") -> models.ClaudeAnalysis:
    analysis = models.ClaudeAnalysis(
        opportunity_id=opportunity.id,
        state=state,
        model="sonnet",
        prompt_version="2",
        result={"verdict": "maybe", "gaps": gaps},
    )
    session.add(analysis)
    session.commit()
    return analysis


def test_claude_mentions_are_the_gaps_the_dictionary_knows():
    result = {
        "gaps": [
            {"skill": "Kubernetes (production)", "requirement": "must_have"},
            {"skill": "Kafka or RabbitMQ", "requirement": "nice_to_have"},
            {"skill": "Kafka streams", "requirement": "must_have"},
            {"skill": "Temporal", "requirement": "must_have"},
            {"skill": "Go", "requirement": "who knows"},
            "not a gap",
        ]
    }
    found = {m.skill: (m.requirement, m.source) for m in scoring_skills.claude_mentions(result)}
    assert found == {
        "Kubernetes": ("required", "claude"),
        # the strongest of the two gaps that name it
        "Kafka": ("required", "claude"),
        "RabbitMQ": ("nice_to_have", "claude"),
        "Go": (None, "claude"),
    }
    assert scoring_skills.claude_mentions(None) == []
    assert scoring_skills.claude_mentions({"gaps": None}) == []


def test_claude_answer_is_stored_with_the_latest_description(session):
    vacancy = ai_analysis_fakes.add_vacancy(session, text="We use Kubernetes and Go.")
    scoring_skills.store_pending(session)
    claude_analysis(session, vacancy, [{"skill": "Go", "requirement": "must_have"}], "failed")
    assert scoring_skills.store_pending(session).snapshots == 0

    analysis = claude_analysis(session, vacancy, [{"skill": "Go", "requirement": "must_have"}])
    assert scoring_skills.store_pending(session).snapshots == 1
    stored = rows(session, opportunity_id=vacancy.id)
    assert stored[("Go", "claude")] == "required" and stored[("Go", "regex")] is None
    snapshot = snapshot_of(session, vacancy)
    assert snapshot.skills_version == f"{profile_skills.VERSION}+claude{analysis.id}"
    assert scoring_skills.store_pending(session).snapshots == 0
    # Claude read the description with its meaning: its answer comes first
    answer = scoring_skills.resolved(session.query(models.OpportunitySkill).all())
    assert answer == {"Kubernetes": None, "Go": "required"}

    # a new description of the vacancy takes the answer over
    record = session.query(models.SourceRecord).filter_by(opportunity_id=vacancy.id).one()
    newer, _ = dedup.add_snapshot(session, record, "We use Kubernetes, Go and Kafka.")
    session.commit()
    assert scoring_skills.store_pending(session).snapshots == 2
    assert ("Go", "claude") in rows(session, snapshot_id=newer.id)
    assert ("Go", "claude") not in rows(session, snapshot_id=snapshot.id)

    # and a newer analysis replaces the older one
    claude_analysis(session, vacancy, [{"skill": "Kafka", "requirement": "nice_to_have"}])
    assert scoring_skills.store_pending(session).snapshots == 1
    stored = rows(session, snapshot_id=newer.id)
    assert stored[("Kafka", "claude")] == "nice_to_have" and ("Go", "claude") not in stored

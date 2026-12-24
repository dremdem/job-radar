"""Tests for job_radar.ai.skills: normalizing gaps, the report, the best set and the
Skills page (docs/skills.md).
"""

import datetime as dt

import ai_analysis_fakes
import pytest

import job_radar.ai.skills as ai_skills
import job_radar.models as models
import job_radar.profile.stack as profile_stack

PROFILE = profile_stack.Profile(known=["Python", "Django"], learnable=["Redis"])


@pytest.mark.parametrize(
    ("raw", "name"),
    [
        ("PySpark", "Spark"),
        ("Apache Spark (big data)", "Spark"),
        ("K8s", "Kubernetes"),
        ("Go (5+ years in production)", "Go"),
        ("Terraform / CloudFormation", "Terraform"),
        ("Observability", "Observability"),
        ("Bachelor's degree in CS", None),
        ("10+ лет опыта", None),
        ("Team lead experience", None),
        ("Fluent German", None),
    ],
)
def test_normalize(raw, name):
    assert ai_skills.normalize(raw) == name


def claude(session, o, gaps, location="ok"):
    session.add(
        models.ClaudeAnalysis(
            opportunity_id=o.id,
            state="done",
            model="sonnet",
            prompt_version="2",
            finished_at=dt.datetime.now(dt.UTC),
            result={"verdict": "maybe", "location": {"verdict": location}, "gaps": gaps},
        )
    )
    session.commit()


def gap(skill, must=True, blocker=False):
    return {"skill": skill, "requirement": "must_have" if must else "nice_to_have",
            "blocker": blocker, "note": "", "quote": f"{skill} in production"}  # fmt: skip


def test_report_counts_and_unlocks(session):
    only_go = ai_analysis_fakes.add_vacancy(session, title="A", text="Python and Go.")
    claude(session, only_go, [gap("Go")])
    go_and_spark = ai_analysis_fakes.add_vacancy(session, title="B", text="Python, Go and Spark.")
    claude(session, go_and_spark, [gap("Golang"), gap("PySpark"), gap("dbt", must=False)])
    blocked = ai_analysis_fakes.add_vacancy(session, title="C", text="Python and Go, UK only.")
    claude(session, blocked, [gap("Go")], location="blocker")
    known = ai_analysis_fakes.add_vacancy(session, title="D", text="Python.")
    claude(session, known, [gap("Django"), gap("Bachelor's degree", blocker=True)])
    ignored = ai_analysis_fakes.add_vacancy(
        session, title="E", text="Go", state=models.OpportunityState.IGNORE
    )
    # ignored without a stack reason: left out
    claude(session, ignored, [gap("Go")])

    report = ai_skills.build_report(session, PROFILE)
    rows = {r.name: r for r in report.rows}
    # only A: B also needs Spark
    assert rows["Go"].must == 3 and rows["Go"].unlock == 1
    assert rows["Spark"].must == 1 and rows["Spark"].unlock == 0
    assert rows["dbt"].nice == 1 and rows["dbt"].must == 0
    # known
    assert "Django" not in rows
    assert report.rows[0].name == "Go"
    assert report.non_tech["Bachelor's degree"] == 1
    assert rows["Go"].level == "unknown" and [e.title for e in rows["Go"].examples][:1] == ["A"]


def test_local_stack_check_counts_too(session):
    o = ai_analysis_fakes.add_vacancy(session, title="Local", text="Terraform required.")
    session.add(models.DescriptionAnalysis(
        snapshot_id=o.source_records[0].snapshots[0].id, opportunity_id=o.id, model="m",
        work_mode="remote", residence=[],
        stack=[{"skill": "Terraform", "status": "required", "quote": "Terraform required."}],
    ))  # fmt: skip
    session.commit()
    rows = {r.name: r for r in ai_skills.build_report(session, PROFILE).rows}
    assert rows["Terraform"].must == 1 and rows["Terraform"].unlock == 1


def test_best_set_is_greedy():
    missing = [{"Go"}, {"Go"}, {"Go", "Spark"}, {"Spark", "Terraform"}, {"Redis"}]
    assert ai_skills.best_set(missing, 1) == ["Go"]
    # Go + Spark opens 3
    assert ai_skills.best_set(missing, 2) == ["Go", "Spark"]
    assert ai_skills.best_set(missing, 3)[:2] == ["Go", "Spark"]


def test_skills_page_and_level_action(client, session):
    o = ai_analysis_fakes.add_vacancy(session, title="Go job", text="Python and Go.")
    claude(session, o, [gap("Go")])
    page = client.get("/skills").text
    assert ">Go<" in page and "Would unlock" in page and 'href="/skills"' in page
    response = client.post("/skills/level", data={"name": "Go", "level": "learnable"})
    assert response.status_code == 200

    assert "Go" in profile_stack.load_profile(client.app.state.settings.profile).learnable
    client.post("/skills/level", data={"name": "Go", "level": "known"})
    profile = profile_stack.load_profile(client.app.state.settings.profile)
    assert "Go" in profile.known and "Go" not in profile.learnable


def test_all_analysed_counts_ignored_too(session):
    o = ai_analysis_fakes.add_vacancy(
        session, title="Ignored", text="Go", state=models.OpportunityState.IGNORE
    )
    claude(session, o, [gap("Go")])
    assert "Go" not in {r.name for r in ai_skills.build_report(session, PROFILE).rows}
    assert "Go" in {r.name for r in ai_skills.build_report(session, PROFILE, everything=True).rows}


def test_sort_rows():
    rows = [ai_skills.SkillRow("Go", must=3, nice=1, unlock=1, scores=[6.0]),
            ai_skills.SkillRow("Azure", must=5, nice=4, unlock=0, scores=[8.0]),
            ai_skills.SkillRow("Redis", must=1, nice=0, unlock=2, level="learnable")]  # fmt: skip
    assert [r.name for r in ai_skills.sort_rows(rows, "must", "desc")] == ["Azure", "Go", "Redis"]
    assert [r.name for r in ai_skills.sort_rows(rows, "name", "asc")] == ["Azure", "Go", "Redis"]
    assert [r.name for r in ai_skills.sort_rows(rows, "avg", "desc")] == [
        "Azure",
        "Go",
        "Redis",
        # no score last
    ]
    assert [r.name for r in ai_skills.sort_rows(rows, "unlock", "asc")] == ["Azure", "Go", "Redis"]
    # default: unlock
    assert ai_skills.sort_rows(rows, "nope", "desc")[0].name == "Redis"


def test_sort_links_on_the_page(client, session):
    o = ai_analysis_fakes.add_vacancy(session, title="Go job", text="Python and Go.")
    claude(session, o, [gap("Go")])
    page = client.get("/skills?sort=must&dir=desc&scope=all").text
    # flips
    assert 'href="/skills?sort=must&dir=asc&days=0&scope=all"' in page
    assert 'href="/skills?sort=nice&dir=desc&days=0&scope=all"' in page
    assert "▼" in page


def test_unknown_terms_are_what_claude_names_and_the_dictionary_does_not_know(session):
    first = ai_analysis_fakes.add_vacancy(session, title="Backend A")
    second = ai_analysis_fakes.add_vacancy(session, title="Backend B")
    claude(
        session,
        first,
        [
            gap("Temporal (workflow engine)"),
            gap("temporal"),
            gap("Kubernetes in production"),
            gap("Fintech domain experience"),
            gap("5+ years of leading teams"),
            gap("Zig", must=False),
        ],
    )
    claude(session, second, [gap("Temporal: durable workflows"), gap("Go / Golang")])

    report = ai_skills.build_report(session, profile_stack.Profile())
    terms = {term.name: term for term in report.unknown}
    # in the dictionary, or not a technology at all: not listed
    assert set(terms) == {"Temporal", "Zig"}
    # counted once per vacancy, the most frequent first
    assert [term.name for term in report.unknown] == ["Temporal", "Zig"]
    assert terms["Temporal"].vacancies == 2 and terms["Zig"].vacancies == 1
    assert {e.opportunity_id for e in terms["Temporal"].examples} == {first.id, second.id}
    # the gap report itself is as before: unknown names are still rows of it
    assert {"Temporal", "Kubernetes", "Go"} <= {row.name for row in report.rows}


def test_unknown_terms_follow_the_period_and_the_scope(session):
    old = ai_analysis_fakes.add_vacancy(session, title="Old")
    old.created_at = dt.datetime.now(dt.UTC) - dt.timedelta(days=60)
    applied = ai_analysis_fakes.add_vacancy(
        session, title="Applied", state=models.OpportunityState.APPLIED
    )
    claude(session, old, [gap("Temporal")])
    claude(session, applied, [gap("Zig")])

    assert [term.name for term in ai_skills.build_report(session, None).unknown] == ["Temporal"]
    assert ai_skills.build_report(session, None, days=30).unknown == []
    everything = ai_skills.build_report(session, None, everything=True)
    assert {term.name for term in everything.unknown} == {"Temporal", "Zig"}


def test_skills_page_lists_unknown_terms(client, session):
    o = ai_analysis_fakes.add_vacancy(session, title="Backend A")
    assert 'id="unknown-terms"' not in client.get("/skills").text
    claude(session, o, [gap("Temporal (workflow engine)")])

    text = client.get("/skills").text
    assert 'id="unknown-terms"' in text
    section = text.split('id="unknown-terms"')[1]
    assert "Temporal" in section and f"/opportunities/{o.id}" in section
    assert "skills.yaml" in section


@pytest.mark.parametrize(
    ("raw", "terms"),
    [
        # one tool per term, whatever the combination
        ("GDAL, Rasterio, GeoPandas", ["GDAL", "Rasterio", "GeoPandas"]),
        ("ArcGIS Pro; QGIS", ["ArcGIS Pro", "QGIS"]),
        ("Houdini FX / VEX", ["Houdini FX", "VEX"]),
        # a known tool in the list does not hide the others
        ("Kafka, Temporal, Docker", ["Temporal"]),
        # a slash inside a name is a part of it
        ("CAN/LIN buses", ["CAN/LIN buses"]),
        ("A/B experiments", []),
        ("A/B-тесты", []),
        # the head, as in the gap table
        ("Temporal (workflow engine)", ["Temporal"]),
        ("n8n: automation of workflows", ["n8n"]),
        # known by what stands in the brackets
        ("Message brokers (Kafka)", []),
        ("Kubernetes in production", []),
        # not technologies
        ("5+ years of experience, Fluent German", []),
        ("", []),
    ],
)
def test_unknown_terms_of_a_gap(raw, terms):
    assert ai_skills.unknown_terms(raw) == terms


def test_a_name_is_not_cut_at_a_slash_inside_a_word():
    assert ai_skills.normalize("PL/SQL packages") == "PL/SQL packages"
    assert ai_skills.normalize("Terraform / CloudFormation") == "Terraform"
    assert ai_skills.normalize("Elm / PureScript") == "Elm"


def test_a_list_of_tools_counts_each_once_per_vacancy(session):
    first = ai_analysis_fakes.add_vacancy(session, title="GIS A")
    second = ai_analysis_fakes.add_vacancy(session, title="GIS B")
    claude(session, first, [gap("GDAL, Rasterio, Kafka"), gap("Rasterio")])
    claude(session, second, [gap("ArcGIS Pro, GDAL")])

    report = ai_skills.build_report(session, profile_stack.Profile())
    assert {term.name: term.vacancies for term in report.unknown} == {
        "GDAL": 2,
        "Rasterio": 1,
        "ArcGIS Pro": 1,
    }
    assert report.unknown[0].name == "GDAL"

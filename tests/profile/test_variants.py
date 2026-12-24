"""Several CVs: which files are variants, the default and the base, what a variant says
beyond the base, the block of the Profile page, and who reads the default one."""

import re

import claude_fakes
import sqlalchemy.orm as sa_orm

import job_radar.ai.claude.analysis as claude_analysis
import job_radar.ai.claude.runner as claude_runner
import job_radar.analytics.cv as analytics_cv
import job_radar.analytics.periods as analytics_periods
import job_radar.models as models
import job_radar.profile.cv as profile_cv
import job_radar.profile.variants as profile_variants

BASE = """# Alex Doe

## Experience

### Senior Engineer, Acme

Mar 2021 - present

- Built the billing API in Python and FastAPI for 40 teams.
- Moved 12 services to Kubernetes.

### Engineer, Globex

Jan 2018 - Feb 2021

- Wrote the Airflow pipelines that load 3 TB a day into PostgreSQL.

## Skills

Python, FastAPI, Kubernetes, Airflow, PostgreSQL
"""
BACKEND = """# Alex Doe, backend engineer

## Experience

### Senior Engineer, Acme

2021 - present

- Built the billing API in Python and FastAPI for 40 teams.

## Skills

Python, FastAPI, PostgreSQL
"""
DATA = """# Alex Doe, data engineer

## Experience

### Engineer, Globex

Jan 2018 - Feb 2021

- Wrote the Airflow and Spark pipelines that load 3 TB a day into PostgreSQL.

### Analyst, Initech

2015 - 2017

- Kept the reports in SQL.

## Skills

Python, Airflow, Spark, PostgreSQL
"""


def paths(cv_path, cv_dir) -> profile_variants.Paths:
    return profile_variants.Paths(cv_path, cv_dir)


def names(variants) -> list[str]:
    return [variant.name for variant in variants]


def test_no_variants_without_files(cv_path, tmp_path):
    assert profile_variants.found(paths(None, None)) == []
    # a path and a folder that are not there
    assert profile_variants.found(paths(cv_path, tmp_path / "cvs")) == []


def test_one_file_is_the_only_variant(cv_path):
    cv_path.write_text(BASE)
    (variant,) = profile_variants.found(paths(cv_path, None))
    assert variant.name == "cv"
    assert variant.cv == profile_cv.load(cv_path)


def test_the_folder_gives_a_variant_per_markdown_file(cv_dir):
    (cv_dir / "data.md").write_text(DATA)
    (cv_dir / "Backend.md").write_text(BACKEND)
    # not a CV: the readme, a hidden file, another kind of file, a file of a subfolder
    (cv_dir / "README.md").write_text("How these files are built.")
    (cv_dir / ".draft.md").write_text(BASE)
    (cv_dir / "backend.pdf").write_bytes(b"%PDF")
    (cv_dir / "old").mkdir()
    (cv_dir / "old" / "2019.md").write_text(BASE)
    found = profile_variants.found(paths(None, cv_dir))
    assert names(found) == ["Backend", "data"]
    assert found[1].cv.digest == profile_cv.digest(DATA.encode())


def test_the_one_file_comes_first_and_keeps_its_name(cv_path, cv_dir):
    cv_path.write_text(BASE)
    (cv_dir / "backend.md").write_text(BACKEND)
    # a file of the folder called like the one file is left out
    (cv_dir / "cv.md").write_text(DATA)
    found = profile_variants.found(paths(cv_path, cv_dir))
    assert names(found) == ["cv", "backend"]
    assert found[0].cv.path == cv_path


def test_the_one_file_inside_the_folder_is_listed_once(cv_dir):
    (cv_dir / "backend.md").write_text(BACKEND)
    (cv_dir / "data.md").write_text(DATA)
    found = profile_variants.found(paths(cv_dir / "data.md", cv_dir))
    assert names(found) == ["data", "backend"]


def test_a_changed_file_is_read_again(cv_dir):
    (cv_dir / "backend.md").write_text(BACKEND)
    before = profile_variants.found(paths(None, cv_dir))[0].cv.digest
    (cv_dir / "backend.md").write_text(BACKEND + "\nRedis as a cache.\n")
    after = profile_variants.found(paths(None, cv_dir))[0].cv
    assert after.digest != before and "Redis" in after.text
    # ... and a deleted one is gone
    (cv_dir / "backend.md").unlink()
    assert profile_variants.found(paths(None, cv_dir)) == []


def test_marks_are_stored_as_names(session):
    assert profile_variants.load_marks(session) == profile_variants.Marks()
    profile_variants.save_marks(session, profile_variants.Marks("backend", "full"))
    assert profile_variants.load_marks(session) == profile_variants.Marks("backend", "full")
    stored = session.get(models.AppSetting, profile_variants.SETTINGS_KEY).value
    assert stored == {"default": "backend", "base": "full", "roles": {}}
    profile_variants.save_marks(session, profile_variants.Marks("backend", None))
    assert profile_variants.load_marks(session).base is None


def test_roles_are_stored_with_the_marks_and_find_the_variants(session, cv_dir):
    (cv_dir / "backend.md").write_text(BACKEND)
    (cv_dir / "data.md").write_text(DATA)
    roles = {"backend": ("backend", "fullstack"), "data": ("data_engineer",), "gone": ()}
    profile_variants.save_marks(session, profile_variants.Marks(roles=roles))
    marks = profile_variants.load_marks(session)
    # a variant without a role is not stored
    assert marks.roles == {"backend": ("backend", "fullstack"), "data": ("data_engineer",)}
    found = profile_variants.found(paths(None, cv_dir))
    assert names(profile_variants.tagged(found, marks, "fullstack")) == ["backend"]
    assert names(profile_variants.tagged(found, marks, "data_engineer")) == ["data"]
    assert profile_variants.tagged(found, marks, "qa") == []


def test_the_default_is_the_marked_one_or_the_first(cv_dir):
    (cv_dir / "backend.md").write_text(BACKEND)
    (cv_dir / "data.md").write_text(DATA)
    found = profile_variants.found(paths(None, cv_dir))
    marks = profile_variants.Marks
    assert profile_variants.default(found, marks()).name == "backend"
    assert profile_variants.default(found, marks("data")).name == "data"
    # the file of the marked one is gone: the first again
    assert profile_variants.default(found, marks("gone")).name == "backend"
    assert profile_variants.default([], marks("data")) is None
    # a base is there only when it is marked and its file is
    assert profile_variants.base(found, marks()) is None
    assert profile_variants.base(found, marks(base="data")).name == "data"
    assert profile_variants.base(found, marks(base="gone")) is None


def test_the_cv_in_effect_is_the_default_one(session, cv_path, cv_dir):
    assert profile_variants.in_effect(session, paths(cv_path, cv_dir)) is None
    cv_path.write_text(BASE)
    (cv_dir / "data.md").write_text(DATA)
    both = paths(cv_path, cv_dir)
    assert profile_variants.in_effect(session, both).path == cv_path
    profile_variants.save_marks(session, profile_variants.Marks("data"))
    assert profile_variants.in_effect(session, both).path == cv_dir / "data.md"
    # without paths: the ones of the environment, which the tests point at the same files
    assert profile_variants.in_effect(session).path == cv_dir / "data.md"


def test_a_variant_that_selects_from_the_base_says_nothing_beyond_it():
    found = profile_variants.beyond(BACKEND, BASE)
    # "2021 - present" is the base's "Mar 2021 - present": a year is any month of it
    assert found == profile_variants.Beyond()
    assert not found


def test_what_a_variant_says_beyond_the_base():
    found = profile_variants.beyond(DATA, BASE)
    # Spark is named here and not in the base; SQL is in neither list of the base, but
    # PostgreSQL is not SQL: the dictionary keeps them apart
    assert "Spark" in found.technologies
    assert "Python" not in found.technologies and "Airflow" not in found.technologies
    # the job of 2015 - 2017 is not in the base; the one of 2018 - 2021 is
    assert found.ranges == ("2015 - 2017",)
    assert found


def test_dates_agree_only_when_they_may_be_the_same():
    base = "## Experience\n\nMar 2021 - Jan 2024\n"
    beyond = profile_variants.beyond
    assert beyond("## Experience\n\n2021 - 2024\n", base).ranges == ()
    assert beyond("## Experience\n\n03/2021 - 01/2024\n", base).ranges == ()
    # another month, another year, or still going on
    assert beyond("## Experience\n\nApr 2021 - Jan 2024\n", base).ranges == ("Apr 2021 - Jan 2024",)
    assert beyond("## Experience\n\n2021 - 2025\n", base).ranges == ("2021 - 2025",)
    assert beyond("## Experience\n\n2021 - present\n", base).ranges == ("2021 - present",)


def block(page: str) -> str:
    return re.search(r'<section id="cv-check".*?</section>', page, re.DOTALL)[0]


def rows(found: str) -> list[tuple[str, bool, bool]]:
    """The table of the block: name, is the default, is the base."""
    table = []
    for name, row in re.findall(r'<tr data-variant="([^"]+)">(.*?)</tr>', found, re.DOTALL):
        default, base = re.findall(r'name="(?:default|base)"[^>]*?( checked)?>', row)
        table.append((name, bool(default), bool(base)))
    return table


def details(found: str, name: str) -> str:
    pattern = rf'<details class="cv-variant"[^>]*data-variant="{name}".*?</details>'
    return re.search(pattern, found, re.DOTALL)[0]


def test_one_cv_keeps_the_block_as_it_was(client, cv_path, cv_dir):
    cv_path.write_text(BASE)
    found = block(client.get("/profile").text)
    assert "Your CV<" in found and "Your CVs" not in found
    assert 'id="cv-variants"' not in found and 'id="cv-rules"' in found


def test_an_empty_folder_says_so(client, cv_dir):
    found = block(client.get("/profile").text)
    assert 'id="cv-missing"' in found and str(cv_dir) in found


def test_profile_page_lists_the_variants(client, cv_path, cv_dir):
    cv_path.write_text(BASE)
    (cv_dir / "backend.md").write_text(BACKEND)
    (cv_dir / "data.md").write_text(DATA)
    found = block(client.get("/profile").text)
    assert "Your CVs" in found
    # the file of JOB_RADAR_CV_PATH is the default until another is chosen; no base
    assert rows(found) == [("cv", True, False), ("backend", False, False), ("data", False, False)]
    assert re.search(r'name="base" value=""[^>]* checked', found)
    assert 'id="cv-lost"' not in found
    # every variant has its own check, the default one open; nothing is compared yet
    assert re.search(r'<details class="cv-variant"[^>]*data-variant="cv" open', found)
    assert "data-rule=" in details(found, "data")
    assert f"{profile_cv.words(DATA)}</td>" in found
    assert "data-beyond" not in found


def test_the_marks_are_saved_and_the_others_compared_with_the_base(client, cv_path, cv_dir):
    cv_path.write_text(BASE)
    (cv_dir / "backend.md").write_text(BACKEND)
    (cv_dir / "data.md").write_text(DATA)
    saved = client.post(
        "/profile/cv", data={"default": "backend", "base": "cv"}, follow_redirects=False
    )
    assert saved.status_code == 303 and saved.headers["location"] == "/profile#cv-check"
    found = block(client.get("/profile").text)
    assert rows(found) == [("cv", False, True), ("backend", True, False), ("data", False, False)]
    assert re.search(r'<details class="cv-variant"[^>]*data-variant="backend" open', found)
    # the base is compared with nothing, the one that selects from it says nothing more
    assert "data-beyond" not in details(found, "cv")
    assert 'data-beyond="nothing"' in details(found, "backend")
    data = details(found, "data")
    assert "Spark" in re.search(r'data-beyond="technologies".*?</p>', data, re.DOTALL)[0]
    assert "2015 - 2017" in re.search(r'data-beyond="ranges".*?</p>', data, re.DOTALL)[0]
    # no base again
    client.post("/profile/cv", data={"default": "backend", "base": ""})
    assert "data-beyond" not in block(client.get("/profile").text)


def test_a_name_without_a_file_is_not_saved_and_a_lost_one_is_shown(
    client, session, cv_path, cv_dir
):
    cv_path.write_text(BASE)
    (cv_dir / "backend.md").write_text(BACKEND)
    client.post("/profile/cv", data={"default": "nothing", "base": "backend"})
    assert profile_variants.load_marks(session) == profile_variants.Marks(None, "backend")
    # the file of a mark is renamed
    (cv_dir / "backend.md").rename(cv_dir / "api.md")
    found = block(client.get("/profile").text)
    lost = re.search(r'id="cv-lost".*?</p>', found, re.DOTALL)[0]
    assert "backend" in lost and "base" in lost
    assert rows(found) == [("cv", True, False), ("api", False, False)]


def test_each_variant_is_compared_with_the_profile(client, cv_path, cv_dir, profile_path):
    cv_path.write_text(BASE)
    (cv_dir / "backend.md").write_text(BACKEND)
    profile_path.write_text("known: [Python, FastAPI, Kubernetes, Airflow, PostgreSQL]\n")
    found = block(client.get("/profile").text)
    assert 'id="cv-agrees"' in details(found, "cv")
    missing = re.search(r'data-compared="missing".*?</p>', details(found, "backend"), re.DOTALL)
    assert "Kubernetes" in missing[0] and "Airflow" in missing[0] and "Python" not in missing[0]


def test_the_analytics_section_reads_the_default_variant(session, cv_path, cv_dir):
    cv_path.write_text(BASE)
    (cv_dir / "data.md").write_text(DATA)
    period = analytics_periods.current(analytics_periods.load_length(session))
    assert analytics_cv.build(session, period)["digest"] == profile_cv.load(cv_path).digest
    profile_variants.save_marks(session, profile_variants.Marks("data"))
    assert analytics_cv.build(session, period)["digest"] == profile_cv.digest(DATA.encode())


def test_the_analysis_reads_the_default_variant(session, cv_path, cv_dir, tmp_path):
    cv_path.write_text(BASE)
    (cv_dir / "data.md").write_text(DATA)
    profile_variants.save_marks(session, profile_variants.Marks("data"))
    o = claude_fakes.vacancy(session)
    claude_analysis.enqueue(session, [o.id])
    runner = claude_fakes.FakeRunner(
        [claude_runner.Reply("{}", dict(claude_fakes.RESULT), "sess-1", None)]
    )
    factory = sa_orm.sessionmaker(bind=session.get_bind(), expire_on_commit=False)
    worker = claude_analysis.Worker(
        factory, runner, profile_path=tmp_path / "profile.yaml", cv_path=cv_path, cv_dir=cv_dir
    )
    assert worker.run_once()
    prompt = runner.calls[0]["prompt"]
    assert "Alex Doe, data engineer" in prompt and "Senior Engineer, Acme" not in prompt

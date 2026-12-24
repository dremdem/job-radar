"""The CV of one vacancy: the suggestion by the role of the title, the user's own choice
on the card, what Claude's analysis reads and remembers, and the mark for a match made
with another CV."""

import re

import claude_fakes
import sqlalchemy.orm as sa_orm

import job_radar.ai.claude.analysis as claude_analysis
import job_radar.ai.claude.runner as claude_runner
import job_radar.models as models
import job_radar.profile.cv as profile_cv
import job_radar.profile.variants as profile_variants
import job_radar.review.cv as review_cv

BACKEND = "# Alex Doe, backend engineer\n\nPython, FastAPI and PostgreSQL for 8 years.\n"
DATA = "# Alex Doe, data engineer\n\nAirflow, Spark and PostgreSQL pipelines.\n"
RUSSIAN = "# Алекс Доу, бэкенд-разработчик\n\nPython, FastAPI и PostgreSQL, 8 лет опыта.\n"
ROLES = {"backend": ("backend",), "data": ("data_engineer",)}


def folder(cv_dir, **files: str) -> list[profile_variants.Variant]:
    for name, text in files.items():
        (cv_dir / f"{name}.md").write_text(text)
    return profile_variants.found(profile_variants.Paths(None, cv_dir))


def marks(default=None, roles=None) -> profile_variants.Marks:
    return profile_variants.Marks(default=default, roles=ROLES if roles is None else roles)


def suggested(variants, marks_, title, description=None) -> tuple[str | None, str, bool]:
    variant, role, by_role = review_cv.suggest(variants, marks_, title, description)
    return (variant.name if variant else None), role, by_role


def test_the_role_of_the_title_suggests_the_cv(cv_dir):
    variants = folder(cv_dir, backend=BACKEND, data=DATA)
    assert suggested(variants, marks(), "Senior Backend Engineer") == ("backend", "backend", True)
    found = suggested(variants, marks(), "Data Engineer (Remote)")
    assert found == ("data", "data_engineer", True)


def test_without_a_mark_for_the_role_the_default_is_suggested(cv_dir):
    variants = folder(cv_dir, backend=BACKEND, data=DATA)
    assert suggested(variants, marks(), "QA Engineer") == ("backend", "qa", False)
    assert suggested(variants, marks(default="data"), "QA Engineer") == ("data", "qa", False)
    # a title no rule reads, and no title at all
    assert suggested(variants, marks(default="data"), "Wizard")[0] == "data"
    assert suggested(variants, marks(default="data"), None)[0] == "data"
    assert suggested([], marks(), "Backend Engineer") == (None, "backend", False)


def test_of_several_for_a_role_the_language_of_the_vacancy_decides(cv_dir):
    variants = folder(cv_dir, backend=BACKEND, backend_ru=RUSSIAN)
    both = marks(roles={"backend": ("backend",), "backend_ru": ("backend",)})
    assert suggested(variants, both, "Backend Engineer")[0] == "backend"
    assert suggested(variants, both, "Бэкенд-разработчик (Python)")[0] == "backend_ru"
    # an English title over a Russian description
    russian = "Мы ищем разработчика в команду платформы. Требования: Python, FastAPI."
    assert suggested(variants, both, "Backend Engineer", russian)[0] == "backend_ru"


def test_of_several_in_one_language_the_default_then_the_first(cv_dir):
    variants = folder(cv_dir, api=BACKEND, backend=BACKEND + "\nDjango too.\n")
    both = profile_variants.Marks(roles={"api": ("backend",), "backend": ("backend",)})
    assert suggested(variants, both, "Backend Engineer")[0] == "api"
    chosen = profile_variants.Marks("backend", roles=both.roles)
    assert suggested(variants, chosen, "Backend Engineer")[0] == "backend"


def test_cyrillic_reads_the_letters_only():
    assert review_cv.cyrillic("Разработчик Python (FastAPI, PostgreSQL), удалённо")
    assert not review_cv.cyrillic("Backend Engineer, Москва")
    assert not review_cv.cyrillic("") and not review_cv.cyrillic("2021 - 2024")


def test_the_choice_of_the_user_wins_over_the_suggestion(session, cv_dir):
    folder(cv_dir, backend=BACKEND, data=DATA)
    profile_variants.save_marks(session, marks())
    o = claude_fakes.vacancy(session, title="Senior Backend Engineer")
    paths = profile_variants.Paths(None, cv_dir)
    found = review_cv.of(session, o, paths)
    assert (found.name, found.suggested.name, found.own, found.by_role) == (
        "backend",
        "backend",
        False,
        True,
    )
    assert found.names == ("backend", "data") and found.default == "backend"
    review_cv.choose(session, o, "data")
    found = review_cv.of(session, o, paths)
    assert (found.name, found.suggested.name, found.own, found.lost) == (
        "data",
        "backend",
        True,
        None,
    )
    # the file of the choice is gone: the suggestion again, and the page can say so
    (cv_dir / "data.md").rename(cv_dir / "pipelines.md")
    found = review_cv.of(session, o, paths)
    assert (found.name, found.own, found.lost) == ("backend", False, "data")
    # back to the suggestion
    review_cv.choose(session, o, None)
    assert session.get(models.Opportunity, o.id).cv_variant is None
    assert review_cv.of(session, o, paths).lost is None


def test_no_cv_no_choice(session, cv_dir):
    o = claude_fakes.vacancy(session)
    found = review_cv.of(session, o, profile_variants.Paths(None, cv_dir))
    assert found.variant is None and found.name is None and found.names == ()


def worker(session, runner, tmp_path, cv_dir):
    factory = sa_orm.sessionmaker(bind=session.get_bind(), expire_on_commit=False)
    return claude_analysis.Worker(
        factory, runner, profile_path=tmp_path / "profile.yaml", cv_path=None, cv_dir=cv_dir
    )


def reply() -> claude_runner.Reply:
    return claude_runner.Reply("{}", dict(claude_fakes.RESULT), "sess-1", None)


def test_the_analysis_reads_the_cv_of_the_vacancy_and_remembers_it(session, cv_dir, tmp_path):
    folder(cv_dir, backend=BACKEND, data=DATA)
    profile_variants.save_marks(session, marks())
    backend = claude_fakes.vacancy(session, title="Senior Backend Engineer")
    data = claude_fakes.vacancy(session, title="Data Engineer")
    claude_analysis.enqueue(session, [backend.id, data.id])
    runner = claude_fakes.FakeRunner([reply(), reply(), reply()])
    one = worker(session, runner, tmp_path, cv_dir)
    assert one.run_once() and one.run_once()
    first, second = (call["prompt"] for call in runner.calls)
    assert "backend engineer" in first and "data engineer" not in first
    assert "data engineer" in second and "backend engineer" not in second
    session.expire_all()
    stored = claude_analysis.latest(session, backend.id)
    assert stored.cv_variant == "backend"
    assert stored.cv_version == profile_cv.digest(BACKEND.encode())
    assert claude_analysis.latest(session, data.id).cv_variant == "data"
    # the user's choice is what the next run reads
    review_cv.choose(session, backend, "data")
    claude_analysis.enqueue(session, [backend.id])
    assert one.run_once()
    assert "data engineer" in runner.calls[2]["prompt"]
    session.expire_all()
    assert claude_analysis.latest(session, backend.id).cv_variant == "data"


def test_an_analysis_without_a_cv_stores_no_variant(session, cv_dir, tmp_path):
    o = claude_fakes.vacancy(session)
    claude_analysis.enqueue(session, [o.id])
    assert worker(session, claude_fakes.FakeRunner([reply()]), tmp_path, cv_dir).run_once()
    session.expire_all()
    stored = claude_analysis.latest(session, o.id)
    assert stored.state == "done" and stored.cv_variant is None and stored.cv_version is None


def test_an_old_analysis_counts_as_made_with_the_default():
    old = models.ClaudeAnalysis(state="done")
    assert review_cv.made_with(old, "backend") == "backend"
    new = models.ClaudeAnalysis(state="done", cv_variant="data")
    assert review_cv.made_with(new, "backend") == "data"
    assert review_cv.made_with(None, "backend") is None


def section(client, opportunity_id: int) -> str:
    return client.get(f"/opportunities/{opportunity_id}/claude").text


def chooser(page: str) -> tuple[str, list[tuple[str, bool]]]:
    """The select of the card: the CV in effect, and each option with whether it is the
    selected one."""
    form = re.search(r'<form class="cv-choice.*?</form>', page, re.DOTALL)[0]
    options = [
        (value, bool(selected))
        for value, selected in re.findall(r'<option value="([^"]*)"( selected)?>', form)
    ]
    return re.search(r'data-in-effect="([^"]*)"', form)[1], options


def test_one_cv_shows_no_choice_on_the_card(client, session, cv_path):
    cv_path.write_text(BACKEND)
    o = claude_fakes.vacancy(session)
    assert 'id="cv-choice"' not in section(client, o.id)
    assert 'id="cv-choice"' not in client.get(f"/opportunities/{o.id}").text


def test_the_card_shows_the_suggested_cv_and_takes_another(client, session, cv_dir):
    folder(cv_dir, backend=BACKEND, data=DATA)
    profile_variants.save_marks(session, marks())
    o = claude_fakes.vacancy(session, title="Senior Backend Engineer")
    page = section(client, o.id)
    assert chooser(page) == ("backend", [("", True), ("data", False)])
    assert "backend (suggested)" in page and "role of the title: Backend" in page
    # the whole page of the vacancy has it too
    assert 'id="cv-choice"' in client.get(f"/opportunities/{o.id}").text
    chosen = client.post(f"/opportunities/{o.id}/cv", data={"variant": "data"})
    assert chooser(chosen.text) == ("data", [("", False), ("data", True)])
    session.expire_all()
    assert session.get(models.Opportunity, o.id).cv_variant == "data"
    # choosing never starts a run
    assert claude_analysis.latest(session, o.id) is None
    back = client.post(f"/opportunities/{o.id}/cv", data={"variant": ""})
    assert chooser(back.text) == ("backend", [("", True), ("data", False)])
    assert client.post(f"/opportunities/{o.id}/cv", data={"variant": "nope"}).status_code == 422


def test_the_card_says_when_no_cv_is_marked_for_the_role(client, session, cv_dir):
    folder(cv_dir, backend=BACKEND, data=DATA)
    profile_variants.save_marks(session, marks(default="data"))
    o = claude_fakes.vacancy(session, title="QA Engineer")
    page = section(client, o.id)
    assert chooser(page)[0] == "data"
    assert "no CV is marked for QA / Test" in page


def analysed(session, opportunity, variant: str | None) -> None:
    session.add(
        models.ClaudeAnalysis(
            opportunity_id=opportunity.id,
            state="done",
            model="sonnet",
            prompt_version="4",
            result=dict(claude_fakes.RESULT),
            cv_variant=variant,
        )
    )
    session.commit()


def test_a_match_made_with_another_cv_is_marked(client, session, cv_dir):
    folder(cv_dir, backend=BACKEND, data=DATA)
    profile_variants.save_marks(session, marks())
    o = claude_fakes.vacancy(session, title="Senior Backend Engineer")
    analysed(session, o, "backend")
    assert 'id="cv-differs"' not in section(client, o.id)
    queue = client.get("/?tab=all").text
    assert "CV: backend" not in queue
    client.post(f"/opportunities/{o.id}/cv", data={"variant": "data"})
    differs = re.search(r'id="cv-differs".*?</p>', section(client, o.id), re.DOTALL)[0]
    assert "<b>backend</b>" in differs and "<b>data</b>" in differs
    # the queue marks the verdict; nothing was queued by the change
    assert "CV: backend, now data" in client.get("/?tab=all").text
    session.expire_all()
    assert claude_analysis.latest(session, o.id).state == "done"


def test_an_analysis_from_before_the_variants_read_the_default(client, session, cv_dir):
    folder(cv_dir, backend=BACKEND, data=DATA)
    profile_variants.save_marks(session, marks())
    backend = claude_fakes.vacancy(session, title="Senior Backend Engineer")
    data = claude_fakes.vacancy(session, title="Data Engineer")
    analysed(session, backend, None)
    analysed(session, data, None)
    # the default is backend: the backend vacancy agrees, the data one does not
    assert 'id="cv-differs"' not in section(client, backend.id)
    assert 'id="cv-differs"' in section(client, data.id)


def test_roles_are_ticked_and_saved_on_the_profile_page(client, session, cv_dir):
    folder(cv_dir, backend=BACKEND, data=DATA)
    page = client.get("/profile").text
    assert 'name="roles" value="backend|backend"' in page
    assert (
        'name="roles" value="data|data_engineer"' in page
        and " checked"
        not in re.search(
            r'<fieldset class="cv-roles small" data-roles="data">.*?</fieldset>', page, re.DOTALL
        )[0]
    )
    client.post(
        "/profile/cv",
        data={
            "default": "backend",
            "base": "",
            "roles": ["backend|backend", "backend|fullstack", "data|data_engineer", "data|nope"],
        },
    )
    session.expire_all()
    assert profile_variants.load_marks(session).roles == {
        "backend": ("backend", "fullstack"),
        "data": ("data_engineer",),
    }
    page = client.get("/profile").text
    assert re.search(r'value="backend\|fullstack" checked', page)
    assert not re.search(r'value="backend\|data_engineer" checked', page)

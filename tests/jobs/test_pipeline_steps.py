"""Tests for job_radar.jobs.pipeline.run_sync: every step runs on its own, failures are
reported with a hint and do not stop the rest (docs/queue.md#sync).
"""

import google.auth.exceptions as auth_exceptions

import job_radar.config as config
import job_radar.jobs.pipeline as jobs_pipeline


def settings(tmp_path, database_url, **extra) -> config.Settings:
    base = {
        "database_url": database_url,
        "gmail_token": tmp_path / "missing.json",
        "himalayas": False,
        "fdetimes": False,
        "ats": False,
        "ai_analysis": False,
    }
    return config.Settings(**(base | extra))


def by_key(steps):
    return {s.key: s for s in steps}


def test_gmail_failure_does_not_stop_the_other_steps(tmp_path, engine, database_url):
    # Set up half way: the OAuth client file is there, the token is not.
    client = tmp_path / "client.json"
    client.write_text("{}")
    lines, snapshots = [], []
    steps = jobs_pipeline.run_sync(
        settings(tmp_path, database_url, gmail_client_secret=client),
        lines.append,
        on_steps=lambda s: snapshots.append([(x.key, x.state) for x in s]),
    )
    found = by_key(steps)
    assert found["gmail"].state == "failed"
    assert "./jr auth" in found["gmail"].summary
    for key in ("linkedin", "mail"):
        assert found[key].state == "done", found[key]
    # Disabled sources are listed as off, not run.
    for key in ("linkedin_search", "telegram", "himalayas", "fdetimes", "descriptions", "ai"):
        assert found[key].state == "off"
    # Progress is reported while it runs: the first snapshot has everything waiting.
    assert all(state in ("waiting", "off") for _, state in snapshots[0])
    assert ("gmail", "running") in snapshots[1]
    assert any("rejections:" in line for line in lines)


def test_gmail_never_set_up_is_off_not_failed(tmp_path, engine, database_url):
    """A fresh clone has neither the OAuth client file nor the token (#8)."""
    found = by_key(
        jobs_pipeline.run_sync(
            settings(tmp_path, database_url, gmail_client_secret=tmp_path / "none.json"), print
        )
    )
    assert found["gmail"].state == "off"
    assert found["gmail"].summary == "not set up (docs/gmail.md)"
    assert not [s for s in found.values() if s.state == "failed"]
    assert found["mail"].state == "done"


def test_expired_token_reads_as_a_hint():
    error = auth_exceptions.RefreshError("invalid_grant: Token has been expired or revoked.", {})
    assert jobs_pipeline.describe_error(error) == (
        "Gmail access expired or revoked: run `./jr auth` (docs/gmail.md)"
    )


def test_a_failing_source_is_reported_and_the_rest_runs(
    tmp_path, engine, database_url, monkeypatch
):
    def broken(session, settings, echo, client=None):
        raise RuntimeError("Himalayas is down")

    monkeypatch.setattr(jobs_pipeline, "import_himalayas", broken)
    steps = by_key(jobs_pipeline.run_sync(settings(tmp_path, database_url, himalayas=True), print))
    assert steps["himalayas"].state == "failed"
    assert steps["himalayas"].summary == "Himalayas is down"
    assert steps["mail"].state == "done"


def test_summary_is_the_step_result_without_prefix(tmp_path, engine, database_url, monkeypatch):
    def fake(session, settings, echo, client=None):
        echo("himalayas: 5 pages, 75 fresh jobs, 42 new")

    monkeypatch.setattr(jobs_pipeline, "import_himalayas", fake)
    steps = by_key(jobs_pipeline.run_sync(settings(tmp_path, database_url, himalayas=True), print))
    assert steps["himalayas"].summary == "5 pages, 75 fresh jobs, 42 new"


def test_local_model_is_off_by_default(monkeypatch):
    # Claude does the filtering now; the Ollama step is opt-in (#223).
    monkeypatch.delenv("JOB_RADAR_AI_ANALYSIS", raising=False)
    assert config.Settings(_env_file=None).ai_analysis is False


def test_analytics_is_the_last_step_and_stores_finished_periods(tmp_path, engine, database_url):
    """The sync ends by storing the reports that are missing and the size of the queue
    (docs/analytics.md)."""
    import datetime as dt

    import sqlalchemy as sa

    import job_radar.analytics.periods as analytics_periods
    import job_radar.db as db
    import job_radar.dedup as dedup
    import job_radar.models as models

    week = analytics_periods.previous("week", analytics_periods.current("week"))
    with db.make_session_factory(engine)() as session:
        session.add(
            models.Opportunity(
                title="Python Developer",
                company=dedup.get_or_create_company(session, "Acme"),
                created_at=week.bounds()[0] + dt.timedelta(hours=12),
            )
        )
        session.commit()
    quiet = {"hackernews": False, "remoteok": False, "jobicy": False, "boards": False}
    config_ = settings(tmp_path, database_url, gmail_client_secret=tmp_path / "none.json", **quiet)
    lines = []
    steps = jobs_pipeline.run_sync(config_, lines.append)
    assert steps[-1].key == "analytics"
    assert steps[-1].state == "done"
    assert steps[-1].summary == f"stored {week.label}"
    again = jobs_pipeline.run_sync(config_, lines.append)
    assert again[-1].summary == "up to date"
    with db.make_session_factory(engine)() as session:
        assert session.scalar(sa.select(sa.func.count()).select_from(models.AnalyticsReport)) == 1
        # and writes down the size of the queue once for today
        (snapshot,) = session.scalars(sa.select(models.QueueSnapshot)).all()
        assert snapshot.day == analytics_periods.local_day(dt.datetime.now(dt.UTC))
        assert snapshot.counts["new"] == 1


def test_sync_stores_the_skills_of_new_descriptions(tmp_path, database_url, engine, monkeypatch):
    """The Skills step writes down what the descriptions name, a limited number per sync
    (docs/skills.md#mentions)."""
    import ai_analysis_fakes
    import sqlalchemy as sa

    import job_radar.db as db
    import job_radar.models as models

    with db.make_session_factory(engine)() as session:
        for n in range(3):
            ai_analysis_fakes.add_vacancy(session, title=f"Dev {n}", text="Python and Kafka.")
    monkeypatch.setattr(jobs_pipeline, "SKILLS_PER_SYNC", 2)
    quiet = {"hackernews": False, "remoteok": False, "jobicy": False, "boards": False}
    config_ = settings(tmp_path, database_url, gmail_client_secret=tmp_path / "none.json", **quiet)

    def step(steps: list[jobs_pipeline.Step]) -> jobs_pipeline.Step:
        return next(s for s in steps if s.key == "skills")

    first = step(jobs_pipeline.run_sync(config_, lambda _line: None))
    assert first.state == "done"
    assert first.summary == "read 2 descriptions, 4 mentions, 1 left for the next run"
    assert step(jobs_pipeline.run_sync(config_, lambda _line: None)).summary == (
        "read 1 descriptions, 2 mentions"
    )
    assert step(jobs_pipeline.run_sync(config_, lambda _line: None)).summary == "up to date"
    with db.make_session_factory(engine)() as session:
        assert session.scalar(sa.select(sa.func.count()).select_from(models.OpportunitySkill)) == 6


def advice_setup(session):
    """A period that just ended, with something to rank."""
    import datetime as dt

    import mention_fakes

    import job_radar.analytics.periods as analytics_periods

    week = analytics_periods.previous("week", analytics_periods.current("week"))
    one = mention_fakes.add(session, "Backend Engineer", {"Kafka": "required"}, times=3)
    for vacancy in session.query(type(one)):
        vacancy.created_at = week.bounds()[0] + dt.timedelta(hours=12)
    session.commit()
    return week


ADVICE = {
    "summary": "Kafka.",
    "recommendations": [{"technology": "Kafka", "why": "All ask.", "step": "weeks", "cv": ""}],
}


def test_the_analytics_step_lets_claude_write_the_conclusion(tmp_path, session, database_url):
    """With Claude available the step asks once for the period that just ended, with the
    model and language of the Claude settings and the CV
    (docs/analytics.md#the-conclusion-by-claude)."""
    import claude_fakes

    import job_radar.ai.claude.analysis as claude_analysis
    import job_radar.ai.claude.runner as claude_runner
    import job_radar.analytics.advice as analytics_advice

    week = advice_setup(session)
    cv = tmp_path / "cv.md"
    cv.write_text("Eight years of Python.")
    claude_analysis.save_claude_settings(
        session, claude_analysis.ClaudeSettings(model="opus", language="English")
    )
    runner = claude_fakes.FakeRunner([claude_runner.Reply("", ADVICE, None, 0.1)])
    config_ = settings(tmp_path, database_url, cv_path=cv)
    lines = []

    jobs_pipeline.write_advice(session, config_, lines.append, runner)
    assert lines == [f"analytics: Claude wrote the conclusion on what to learn of {week.label}"]
    (call,) = runner.calls
    assert call["model"] == "opus" and "English" in call["system"]
    assert "Eight years of Python." in call["prompt"]
    assert analytics_advice.load(session, week).data["state"] == "done"
    # written: the next sync asks nothing
    jobs_pipeline.write_advice(session, config_, lines.append, runner)
    assert len(runner.calls) == 1 and len(lines) == 1


def test_the_conclusion_is_not_asked_when_claude_is_off_or_capped(tmp_path, session, database_url):
    import datetime as dt

    import claude_fakes

    import job_radar.ai.claude.analysis as claude_analysis
    import job_radar.models as models

    advice_setup(session)
    runner = claude_fakes.FakeRunner([])
    lines = []
    off = settings(tmp_path, database_url, claude_worker=False)
    jobs_pipeline.write_advice(session, off, lines.append, runner)
    # Claude Code is not installed: nothing to say about it at every sync
    jobs_pipeline.write_advice(session, settings(tmp_path, database_url), lines.append)
    assert lines == []

    claude_analysis.save_claude_settings(session, claude_analysis.ClaudeSettings(daily_cap=1))
    vacancy = session.query(models.Opportunity).first()
    session.add(
        models.ClaudeAnalysis(
            opportunity_id=vacancy.id,
            state="done",
            model="sonnet",
            prompt_version="1",
            started_at=dt.datetime.now(dt.UTC),
        )
    )
    session.commit()
    jobs_pipeline.write_advice(session, settings(tmp_path, database_url), lines.append, runner)
    assert lines == [
        "analytics: the conclusion on what to learn waits, Claude's daily cap is reached"
    ]
    assert runner.calls == []


def test_a_failed_conclusion_is_reported_by_the_step(tmp_path, session, database_url):
    import claude_fakes

    import job_radar.ai.claude.runner as claude_runner

    week = advice_setup(session)
    errors = [claude_runner.ClaudeError("boom"), claude_runner.ClaudeError("usage limit")]
    runner = claude_fakes.FakeRunner(errors)
    lines = []
    config_ = settings(tmp_path, database_url)

    jobs_pipeline.write_advice(session, config_, lines.append, runner)
    jobs_pipeline.write_advice(session, config_, lines.append, runner)
    assert lines == [
        f"analytics: no conclusion on what to learn of {week.label}: boom",
        "analytics: the conclusion on what to learn waits for Claude's usage limit",
    ]


CV_ADVICE = {
    "summary": "Say Kafka.",
    "changes": [
        {
            "kind": "reword",
            "where": "Summary",
            "quote": "Eight years of Python.",
            "advice": "Eight years of Python on streaming systems.",
            "reason": "All three vacancies require Kafka.",
        }
    ],
}


def test_the_analytics_step_lets_claude_write_the_advice_on_the_cv(tmp_path, session, database_url):
    """With Claude available and a CV the step asks once for the period that just ended
    (docs/analytics.md#the-advice-by-claude)."""
    import claude_fakes

    import job_radar.ai.claude.analysis as claude_analysis
    import job_radar.ai.claude.runner as claude_runner
    import job_radar.analytics.cv_advice as analytics_cv_advice
    import job_radar.profile.cv as profile_cv

    week = advice_setup(session)
    cv = tmp_path / "cv.md"
    cv.write_text("Eight years of Python.")
    claude_analysis.save_claude_settings(
        session, claude_analysis.ClaudeSettings(model="opus", language="English")
    )
    runner = claude_fakes.FakeRunner([claude_runner.Reply("", CV_ADVICE, None, 0.1)])
    config_ = settings(tmp_path, database_url, cv_path=cv)
    lines = []

    jobs_pipeline.write_cv_advice(session, config_, lines.append, runner)
    assert lines == [f"analytics: Claude wrote the advice on the CV for {week.label}"]
    (call,) = runner.calls
    assert call["model"] == "opus" and "English" in call["system"]
    assert "Eight years of Python." in call["prompt"]
    row = analytics_cv_advice.load(session, week)
    assert row.data["state"] == "done" and row.data["cv_digest"] == profile_cv.load(cv).digest
    # written: the next sync asks nothing
    jobs_pipeline.write_cv_advice(session, config_, lines.append, runner)
    assert len(runner.calls) == 1 and len(lines) == 1


def test_the_advice_on_the_cv_is_not_asked_without_a_cv_or_claude(tmp_path, session, database_url):
    import datetime as dt

    import claude_fakes

    import job_radar.ai.claude.analysis as claude_analysis
    import job_radar.models as models

    advice_setup(session)
    cv = tmp_path / "cv.md"
    runner = claude_fakes.FakeRunner([])
    lines = []
    # no CV file
    jobs_pipeline.write_cv_advice(
        session, settings(tmp_path, database_url, cv_path=cv), lines.append, runner
    )
    cv.write_text("Eight years of Python.")
    off = settings(tmp_path, database_url, cv_path=cv, claude_worker=False)
    jobs_pipeline.write_cv_advice(session, off, lines.append, runner)
    on = settings(tmp_path, database_url, cv_path=cv)
    # Claude Code is not installed: nothing to say about it at every sync
    jobs_pipeline.write_cv_advice(session, on, lines.append)
    assert lines == []

    claude_analysis.save_claude_settings(session, claude_analysis.ClaudeSettings(daily_cap=1))
    vacancy = session.query(models.Opportunity).first()
    session.add(
        models.ClaudeAnalysis(
            opportunity_id=vacancy.id,
            state="done",
            model="sonnet",
            prompt_version="1",
            started_at=dt.datetime.now(dt.UTC),
        )
    )
    session.commit()
    jobs_pipeline.write_cv_advice(session, on, lines.append, runner)
    assert lines == ["analytics: the advice on the CV waits, Claude's daily cap is reached"]
    assert runner.calls == []


def test_a_failed_advice_on_the_cv_is_reported_by_the_step(tmp_path, session, database_url):
    import claude_fakes

    import job_radar.ai.claude.runner as claude_runner

    week = advice_setup(session)
    cv = tmp_path / "cv.md"
    cv.write_text("Eight years of Python.")
    errors = [claude_runner.ClaudeError("boom"), claude_runner.ClaudeError("usage limit")]
    runner = claude_fakes.FakeRunner(errors)
    lines = []
    config_ = settings(tmp_path, database_url, cv_path=cv)

    jobs_pipeline.write_cv_advice(session, config_, lines.append, runner)
    jobs_pipeline.write_cv_advice(session, config_, lines.append, runner)
    assert lines == [
        f"analytics: no advice on the CV for {week.label}: boom",
        "analytics: the advice on the CV waits for Claude's usage limit",
    ]


def test_the_button_asks_for_the_cv_as_it_is_whatever_the_cap(tmp_path, session, database_url):
    import claude_fakes

    import job_radar.ai.claude.analysis as claude_analysis
    import job_radar.ai.claude.runner as claude_runner
    import job_radar.analytics.cv_advice as analytics_cv_advice

    week = advice_setup(session)
    cv = tmp_path / "cv.md"
    cv.write_text("Eight years of Python.")
    claude_analysis.save_claude_settings(session, claude_analysis.ClaudeSettings(daily_cap=0))
    runner = claude_fakes.FakeRunner([claude_runner.Reply("", CV_ADVICE, None, 0.1)] * 2)
    config_ = settings(tmp_path, database_url, cv_path=cv)

    assert jobs_pipeline.cv_advice_now(session, config_, runner, week).state == "done"
    first = analytics_cv_advice.load(session, week).data["cv_digest"]
    # asked again after an edit: the stored advice follows the file
    cv.write_text("Eight years of Python.\n\nAnd Kafka.\n")
    assert jobs_pipeline.cv_advice_now(session, config_, runner, week).state == "done"
    assert analytics_cv_advice.load(session, week).data["cv_digest"] != first

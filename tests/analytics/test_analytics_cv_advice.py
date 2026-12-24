"""Tests for job_radar.analytics.cv_advice: the advice Claude writes on the CV, once per
finished period and on demand, with every change checked against the text of the CV
(docs/analytics.md#the-advice-by-claude). The CV here is invented.
"""

import datetime as dt
import json
import pathlib

import claude_fakes
import mention_fakes

import job_radar.ai.claude.runner as claude_runner
import job_radar.analytics.advice as analytics_advice
import job_radar.analytics.cv_advice as analytics_cv_advice
import job_radar.analytics.periods as analytics_periods
import job_radar.models as models
import job_radar.profile.cv as profile_cv
import job_radar.profile.stack as profile_stack

WEEK = analytics_periods.Period(dt.date(2026, 12, 7), dt.date(2026, 12, 14))
NEXT = analytics_periods.Period(dt.date(2026, 12, 14), dt.date(2026, 12, 21))
# the Tuesday after the week, and the Tuesday after that
NOW = dt.datetime(2026, 12, 15, 12, tzinfo=dt.UTC)
LATER = dt.datetime(2026, 12, 22, 12, tzinfo=dt.UTC)
REQUIRED = "required"
PROFILE = profile_stack.Profile(known=["Python", "Redis"], learnable=["Kafka"], blockers=["Java"])
TEXT = """# Alex Example

## Experience

### Developer, Initech Data (Mar 2021 - present)

- Built the **ingestion service** in FastAPI and Postgres.
- Mentored the new people of the team.

## Skills

Python, FastAPI, Postgres
"""
ANSWER = {
    "summary": "The CV hides Redis.",
    "changes": [
        {
            "kind": "add",
            "where": "Skills",
            "quote": "redis",
            "advice": "Add Redis to the skills line.",
            "reason": "70% of the vacancies name it and the profile calls it known.",
        },
        {
            "kind": "reword",
            "where": "Experience",
            "quote": "Built the ingestion service in FastAPI and   Postgres.",
            "advice": "Built the ingestion API in FastAPI and PostgreSQL.",
            "reason": "PostgreSQL is in 30% of the vacancies.",
        },
        # not in the CV: Claude may not bring its own facts
        {
            "kind": "shorten",
            "where": "Experience",
            "quote": "Led a team of twelve.",
            "advice": "Cut it.",
            "reason": "Nobody asks.",
        },
        # an add must rest on the CV or on what the profile calls known
        {
            "kind": "add",
            "where": "Skills",
            "quote": "Kafka",
            "advice": "Add Kafka.",
            "reason": "40% ask for it.",
        },
        {"kind": "delete", "where": "", "quote": "Python", "advice": "x", "reason": "y"},
    ],
}


def cv(text: str = TEXT) -> profile_cv.Cv:
    data = text.encode()
    moment = dt.datetime(2026, 12, 1, tzinfo=dt.UTC)
    return profile_cv.Cv(pathlib.Path("cv.md"), text, profile_cv.digest(data), moment)


def reply(structured=ANSWER, cost: float | None = 0.05) -> claude_runner.Reply:
    return claude_runner.Reply("", structured, "session-1", cost)


def seed(session, weeks_ago: int = 0) -> None:
    for title, skills, times in [
        ("Backend Engineer", {"Python": REQUIRED, "Redis": REQUIRED, "Kafka": None}, 4),
        ("Backend Engineer", {"Python": REQUIRED, "PostgreSQL": None, "Redis": None}, 3),
        ("Data Engineer", {"Python": None, "Java": REQUIRED}, 3),
    ]:
        mention_fakes.add(session, title, skills, weeks_ago=weeks_ago, times=times)
    session.commit()


def write(session, runner, **options) -> analytics_advice.Outcome:
    options = {"cv": cv(), "model": "sonnet", "language": "English", "now": NOW} | options
    return analytics_cv_advice.write(session, runner, tz=dt.UTC, profile=PROFILE, **options)


def stored(session) -> list[models.AnalyticsReport]:
    return list(
        session.query(models.AnalyticsReport)
        .filter_by(kind=analytics_cv_advice.KIND)
        .order_by(models.AnalyticsReport.period_start)
    )


def test_a_quote_is_looked_for_without_marks_spaces_and_case():
    quoted = analytics_cv_advice.quoted
    assert quoted("Built the ingestion service in FastAPI and Postgres.", TEXT)
    assert quoted("built the **ingestion service** in fastapi", TEXT)
    assert quoted("- Mentored the new people\n  of the team.", TEXT)
    assert quoted("Developer, Initech Data (Mar 2021 - present)", TEXT)
    assert not quoted("Built the billing service", TEXT)
    # too short to prove anything
    assert not quoted("", TEXT) and not quoted("Py", TEXT)


def test_the_advice_is_written_for_the_period_that_just_ended(session):
    seed(session)
    runner = claude_fakes.FakeRunner([reply()])

    outcome = write(session, runner)
    assert (outcome.period, outcome.state) == (WEEK, "done")
    (row,) = stored(session)
    assert (row.period_start, row.period_end) == (WEEK.start, WEEK.end)
    assert row.data == {
        "state": "done",
        "summary": "The CV hides Redis.",
        # the two changes that start from the CV or the profile
        "changes": ANSWER["changes"][:2],
        "dropped": 3,
        "cv_digest": cv().digest,
        # the name of the CV, when the caller says which of several it is
        "cv_variant": None,
        "partial": False,
        "model": "sonnet",
        "language": "English",
        "prompt_version": analytics_cv_advice.PROMPT_VERSION,
        "cost_usd": 0.05,
        "attempts": 1,
    }
    assert analytics_cv_advice.load(session, WEEK).id == row.id
    assert analytics_cv_advice.latest(session).id == row.id


def test_claude_gets_the_cv_the_numbers_and_no_vacancy(session):
    seed(session)
    one = session.query(models.Opportunity).first()
    session.add(
        models.ClaudeAnalysis(
            opportunity_id=one.id,
            state="done",
            model="sonnet",
            prompt_version="1",
            result={
                "verdict": "maybe",
                "match": 60,
                "gaps": [{"skill": "kafka", "requirement": "must_have", "blocker": False}],
                "cv_keywords": ["event-driven"],
            },
        )
    )
    session.commit()
    runner = claude_fakes.FakeRunner([reply()])

    write(session, runner)
    (call,) = runner.calls
    assert call["model"] == "sonnet" and call["schema"] == analytics_cv_advice.SCHEMA
    assert "English" in call["system"] and not call["web"]
    prompt = call["prompt"]
    assert TEXT.strip() in prompt
    numbers = json.loads(prompt.split("```json\n")[1].split("\n```")[0])
    assert numbers["period"] == WEEK.label and numbers["vacancies_with_description"] == 10
    assert numbers["roles"][0] == {"role": "Backend", "share_percent": 70.0}
    assert numbers["technologies_asked_most"][0] == {
        "technology": "Python",
        "share_percent": 100.0,
        "required_in": 7,
        "trend": "steady",
        "in_cv": True,
        "in_profile": "known",
    }
    assert numbers["cv_names_of_the_most_asked"] == "2 of 5"
    assert numbers["known_but_not_in_cv"] == [{"name": "Redis", "share_percent": 70.0}]
    assert numbers["asked_not_known_not_in_cv"] == [
        {"technology": "Kafka", "share_percent": 40.0, "in_profile": "learnable"}
    ]
    assert numbers["analyses_of_the_period"] == {
        "vacancies_analysed": 1,
        "verdicts": {"apply": 0, "maybe": 1, "skip": 0},
        "average_match_percent": 60,
        "gaps_named_most": [{"skill": "Kafka", "vacancies": 1, "must_have_in": 1}],
        "keywords_not_in_cv": [],
    }
    rules = {one["rule"]: one["fine"] for one in numbers["cv_check"]}
    assert rules == {
        "Length": False,
        "Sections": False,
        "Dates": True,
        "Numbers in bullets": False,
        "Repetition": True,
    }
    assert numbers["profile"] == {
        "known": ["Python", "Redis"],
        "learnable": ["Kafka"],
        "blockers": ["Java"],
    }
    # the vacancies themselves stay at home
    assert "Backend Engineer" not in prompt and "Acme" not in prompt


def test_it_is_written_once_per_period(session):
    seed(session)
    runner = claude_fakes.FakeRunner([reply()])
    write(session, runner)

    outcome = write(session, runner)
    assert (outcome.period, outcome.state) == (None, "nothing")
    assert len(runner.calls) == 1 and len(stored(session)) == 1


def test_nothing_is_asked_without_a_cv_or_without_described_vacancies(session):
    runner = claude_fakes.FakeRunner([])
    assert write(session, runner).state == "nothing"
    seed(session)
    outcome = write(session, runner, cv=None)
    assert (outcome.state, outcome.detail) == ("nothing", "no CV")
    assert runner.calls == [] and stored(session) == []


def test_an_answer_without_a_valid_change_is_a_failure_tried_three_times(session):
    seed(session)
    nothing = {"summary": "s", "changes": ANSWER["changes"][2:]}
    runner = claude_fakes.FakeRunner([reply(nothing), claude_runner.ClaudeError("boom")] * 2)

    assert write(session, runner).state == "failed"
    (row,) = stored(session)
    assert row.data["state"] == "failed" and row.data["attempts"] == 1
    assert "quotes the CV" in row.data["error"]
    assert write(session, runner).detail == "boom"
    assert write(session, runner).state == "failed"
    assert stored(session)[0].data["attempts"] == 3
    # three tries were made: the sync asks no more
    assert write(session, runner).state == "nothing"
    assert len(runner.calls) == 3


def test_a_later_attempt_replaces_the_failure(session):
    seed(session)
    runner = claude_fakes.FakeRunner([claude_runner.ClaudeError("boom"), reply()])
    write(session, runner)
    assert write(session, runner).state == "done"
    (row,) = stored(session)
    assert row.data["state"] == "done" and row.data["attempts"] == 2 and "error" not in row.data


def test_the_usage_limit_is_no_attempt(session):
    seed(session)
    runner = claude_fakes.FakeRunner([claude_runner.ClaudeError("Claude usage limit reached")])
    outcome = write(session, runner)
    assert outcome.state == "waiting" and stored(session) == []


def test_on_demand_any_period_is_written_again_for_the_cv_as_it_is(session):
    seed(session)
    runner = claude_fakes.FakeRunner([reply(), reply()])
    write(session, runner)
    changed = cv(TEXT + "\nRedis as a cache.\n")

    outcome = write(session, runner, cv=changed, period=WEEK)
    assert (outcome.period, outcome.state) == (WEEK, "done")
    (row,) = stored(session)
    assert row.data["cv_digest"] == changed.digest != cv().digest
    assert row.data["attempts"] == 1 and len(runner.calls) == 2


def test_on_demand_a_failure_keeps_the_advice_that_was_there(session):
    seed(session)
    runner = claude_fakes.FakeRunner([reply(), claude_runner.ClaudeError("boom")])
    write(session, runner)

    outcome = write(session, runner, period=WEEK)
    assert (outcome.state, outcome.detail) == ("failed", "boom")
    (row,) = stored(session)
    assert row.data["state"] == "done" and row.data["summary"] == "The CV hides Redis."


def test_an_advice_of_the_running_period_is_partial_and_written_again_when_it_ends(session):
    seed(session)
    runner = claude_fakes.FakeRunner([reply(), reply()])
    # on a Tuesday inside the week
    inside = dt.datetime(2026, 12, 8, 12, tzinfo=dt.UTC)

    outcome = write(session, runner, period=WEEK, now=inside)
    assert outcome.state == "done"
    assert stored(session)[0].data["partial"] is True
    # the week is over: the sync writes it from the whole numbers
    assert analytics_cv_advice.due(session, now=NOW, tz=dt.UTC) == WEEK
    assert write(session, runner).state == "done"
    (row,) = stored(session)
    assert row.data["partial"] is False and len(runner.calls) == 2
    assert analytics_cv_advice.due(session, now=NOW, tz=dt.UTC) is None


def test_the_latest_advice_is_the_one_of_the_newest_period(session):
    seed(session)
    seed(session, weeks_ago=-1)
    runner = claude_fakes.FakeRunner([reply(), reply(), claude_runner.ClaudeError("boom")])
    assert analytics_cv_advice.latest(session) is None
    write(session, runner)
    write(session, runner, now=LATER)
    assert analytics_cv_advice.latest(session).period_start == NEXT.start
    # a failure is not an advice
    session.delete(analytics_cv_advice.load(session, NEXT))
    session.commit()
    write(session, runner, now=LATER)
    assert analytics_cv_advice.latest(session).period_start == WEEK.start


def test_the_advice_names_the_cv_it_was_written_for(session):
    seed(session)
    write(session, claude_fakes.FakeRunner([reply()]), variant="backend")
    (row,) = stored(session)
    assert row.data["cv_variant"] == "backend"


def test_a_failure_names_the_cv_too(session):
    seed(session)
    failed = write(
        session, claude_fakes.FakeRunner([claude_runner.ClaudeError("boom")]), variant="backend"
    )
    assert failed.state == analytics_cv_advice.FAILED
    assert analytics_cv_advice.load(session, WEEK).data["cv_variant"] == "backend"


def test_the_advice_for_another_cv_is_stored_apart(session):
    seed(session)
    write(session, claude_fakes.FakeRunner([reply()]), variant="backend")
    other = dict(ANSWER) | {"summary": "For the data CV."}
    outcome = write(
        session, claude_fakes.FakeRunner([reply(other)]), period=WEEK, variant="data", other=True
    )
    assert outcome.state == analytics_cv_advice.DONE
    assert analytics_cv_advice.load(session, WEEK).data["summary"] == ANSWER["summary"]
    apart = analytics_cv_advice.load(session, WEEK, "data")
    assert apart.data["summary"] == "For the data CV." and apart.data["cv_variant"] == "data"
    assert apart.kind == analytics_cv_advice.kind_of("data") != analytics_cv_advice.KIND
    # the latest advice, which the Profile page links to, is the default one's
    assert analytics_cv_advice.latest(session).kind == analytics_cv_advice.KIND
    # and nothing is due because of it
    assert analytics_cv_advice.due(session, now=NOW, tz=dt.UTC) is None


def test_a_long_name_fits_the_kind(session):
    name = "senior-backend-engineer-python-fastapi-postgresql-remote-europe-2026"
    assert len(analytics_cv_advice.kind_of(name)) <= 32
    assert analytics_cv_advice.kind_of(name) != analytics_cv_advice.kind_of(name + "-v2")
    assert analytics_cv_advice.kind_of() == analytics_cv_advice.KIND


def test_by_itself_the_advice_is_never_stored_apart(session):
    # without a period it is the run of the sync: the default CV, whatever is passed
    seed(session)
    write(session, claude_fakes.FakeRunner([reply()]), variant="data", other=True)
    assert [row.kind for row in session.query(models.AnalyticsReport)] == [analytics_cv_advice.KIND]

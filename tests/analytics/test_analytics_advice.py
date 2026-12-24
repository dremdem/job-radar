"""Tests for job_radar.analytics.advice: the conclusion Claude writes on what to learn,
once per finished period, from the numbers of the period only
(docs/analytics.md#the-conclusion-by-claude).
"""

import datetime as dt
import json

import claude_fakes
import mention_fakes

import job_radar.ai.claude.runner as claude_runner
import job_radar.analytics.advice as analytics_advice
import job_radar.analytics.periods as analytics_periods
import job_radar.models as models
import job_radar.profile.stack as profile_stack

WEEK = analytics_periods.Period(dt.date(2026, 12, 7), dt.date(2026, 12, 14))
# the Tuesday after it
NOW = dt.datetime(2026, 12, 15, 12, tzinfo=dt.UTC)
REQUIRED = "required"
PROFILE = profile_stack.Profile(known=["Python"], learnable=["Kafka"], blockers=["Java"])
ANSWER = {
    "summary": "Kafka is the step that opens the most.",
    "recommendations": [
        {"technology": "kafka", "why": "Named by 40%.", "step": "weeks", "cv": "The queue work."},
        {"technology": "Rust", "why": "Named by 30%.", "step": "months", "cv": ""},
        # not in the ranking: Claude may not bring its own
        {"technology": "Elixir", "why": "It is nice.", "step": "months", "cv": ""},
    ],
}


def reply(structured=ANSWER, cost: float | None = 0.04) -> claude_runner.Reply:
    return claude_runner.Reply("", structured, "session-1", cost)


def seed(session, weeks_ago: int = 0) -> None:
    for title, skills, times in [
        ("Backend Engineer", {"Python": REQUIRED, "Kafka": REQUIRED}, 4),
        ("Backend Engineer", {"Python": REQUIRED, "Rust": None}, 3),
        ("Data Engineer", {"Python": None, "Java": REQUIRED}, 3),
    ]:
        mention_fakes.add(session, title, skills, weeks_ago=weeks_ago, times=times)
    session.commit()


def write(session, runner, **options) -> analytics_advice.Outcome:
    options = {"cv": "Eight years of Python.", "model": "sonnet", "language": "English"} | options
    return analytics_advice.write(session, runner, now=NOW, tz=dt.UTC, profile=PROFILE, **options)


def stored(session) -> list[models.AnalyticsReport]:
    return list(
        session.query(models.AnalyticsReport)
        .filter_by(kind=analytics_advice.KIND)
        .order_by(models.AnalyticsReport.period_start)
    )


def test_the_conclusion_is_written_for_the_period_that_just_ended(session):
    seed(session)
    runner = claude_fakes.FakeRunner([reply()])

    outcome = write(session, runner)
    assert (outcome.period, outcome.state) == (WEEK, "done")
    (row,) = stored(session)
    assert (row.period_start, row.period_end) == (WEEK.start, WEEK.end)
    assert row.data == {
        "state": "done",
        "summary": "Kafka is the step that opens the most.",
        "recommendations": [
            # called as the ranking calls it
            {
                "technology": "Kafka",
                "why": "Named by 40%.",
                "step": "weeks",
                "cv": "The queue work.",
            },
            {"technology": "Rust", "why": "Named by 30%.", "step": "months", "cv": ""},
        ],
        "model": "sonnet",
        "language": "English",
        "prompt_version": analytics_advice.PROMPT_VERSION,
        "cost_usd": 0.04,
        "attempts": 1,
    }
    assert analytics_advice.load(session, WEEK).id == row.id


def test_claude_gets_the_numbers_and_no_vacancy(session):
    seed(session)
    runner = claude_fakes.FakeRunner([reply()])

    write(session, runner)
    (call,) = runner.calls
    assert call["model"] == "sonnet" and call["schema"] == analytics_advice.SCHEMA
    assert "English" in call["system"] and not call["web"]
    prompt = call["prompt"]
    numbers = json.loads(prompt.split("```json\n")[1].split("\n```")[0])
    assert numbers["period"] == WEEK.label and numbers["vacancies_with_description"] == 10
    kafka = numbers["ranking"][0]
    assert kafka == {
        "technology": "Kafka",
        "category": "Messaging",
        "points": 120.0,
        "share_percent": 40.0,
        "vacancies": 4,
        "required_in": 4,
        "would_unlock": 4,
        "trend": "steady",
        "in_profile": "learnable",
    }
    assert [row["technology"] for row in numbers["ranking"]] == ["Kafka", "Java", "Rust"]
    assert numbers["roles"][0] == {"role": "Backend", "share_percent": 70.0}
    assert numbers["profile"] == {"known": ["Python"], "learnable": ["Kafka"], "blockers": ["Java"]}
    assert "Eight years of Python." in prompt
    # the vacancies themselves stay at home
    assert "Acme" not in prompt and "Backend Engineer" not in prompt


def test_it_is_written_once(session):
    seed(session)
    runner = claude_fakes.FakeRunner([reply()])
    write(session, runner)

    assert write(session, runner).state == "nothing"
    assert len(runner.calls) == 1 and analytics_advice.due(session, now=NOW, tz=dt.UTC) is None


def test_the_period_before_is_named_and_earlier_periods_get_nothing(session):
    seed(session)
    seed(session, weeks_ago=1)
    before = analytics_periods.previous("week", WEEK)
    session.add(
        models.AnalyticsReport(
            period_start=before.start,
            period_end=before.end,
            kind=analytics_advice.KIND,
            data={"state": "done", "recommendations": [{"technology": "Go"}]},
        )
    )
    session.commit()
    runner = claude_fakes.FakeRunner([reply()])

    write(session, runner)
    assert "Recommended in the period before: Go" in runner.calls[0]["prompt"]
    # only the period that just ended is written
    assert [row.period_start for row in stored(session)] == [before.start, WEEK.start]
    assert write(session, runner).state == "nothing"


def test_without_a_cv_claude_is_told_so(session):
    seed(session)
    runner = claude_fakes.FakeRunner([reply()])

    write(session, runner, cv=None)
    assert "No CV is configured" in runner.calls[0]["prompt"]


def test_nothing_to_rank_is_nothing_to_ask(session):
    mention_fakes.add(session, "Backend Engineer", None, times=3)
    runner = claude_fakes.FakeRunner([])

    assert write(session, runner).state == "nothing"
    assert runner.calls == [] and stored(session) == []


def test_a_failure_is_stored_and_tried_three_times_in_all(session):
    seed(session)
    errors = [claude_runner.ClaudeError("no answer in 600 s", transient=True)] * 2
    runner = claude_fakes.FakeRunner([*errors, reply(None)])

    outcome = write(session, runner)
    assert (outcome.state, outcome.detail) == ("failed", "no answer in 600 s")
    (row,) = stored(session)
    assert row.data == {"state": "failed", "error": "no answer in 600 s", "attempts": 1}
    write(session, runner)
    # an answer without the structured part is a failure too
    assert write(session, runner).detail == "the answer has no structured result"
    assert stored(session)[0].data["attempts"] == 3
    assert write(session, runner).state == "nothing" and len(runner.calls) == 3


def test_a_later_attempt_replaces_the_failure(session):
    seed(session)
    runner = claude_fakes.FakeRunner([claude_runner.ClaudeError("boom"), reply()])
    write(session, runner)

    assert write(session, runner).state == "done"
    (row,) = stored(session)
    assert row.data["state"] == "done" and row.data["attempts"] == 2
    assert "error" not in row.data


def test_the_usage_limit_is_no_attempt(session):
    seed(session)
    runner = claude_fakes.FakeRunner([claude_runner.ClaudeError("Claude usage limit reached")])

    outcome = write(session, runner)
    assert outcome.state == "waiting" and "usage limit" in outcome.detail
    assert stored(session) == []
    assert analytics_advice.due(session, now=NOW, tz=dt.UTC) == WEEK


def test_a_conclusion_about_something_else_is_a_failure(session):
    seed(session)
    answer = {"summary": "Learn Elixir.", "recommendations": [ANSWER["recommendations"][2]]}
    runner = claude_fakes.FakeRunner([reply(answer)])

    outcome = write(session, runner)
    assert outcome.state == "failed"
    assert outcome.detail == "no recommendation names a technology of the ranking"


def test_the_same_technology_is_recommended_once(session):
    seed(session)
    twice = [ANSWER["recommendations"][0], ANSWER["recommendations"][0] | {"technology": "Kafka"}]
    runner = claude_fakes.FakeRunner([reply({"summary": " ", "recommendations": twice})])

    write(session, runner)
    data = stored(session)[0].data
    assert [item["technology"] for item in data["recommendations"]] == ["Kafka"]
    assert data["summary"] == ""

"""Tests for the Analytics page and its setting: the page opens empty and with data, shows
the stored report of a finished period next to a live current one, and the period chosen
in Settings changes the picker (docs/analytics.md).
"""

import datetime as dt
import re
import threading

import claude_fakes
import fastapi.testclient as fastapi_testclient
import pytest
import sqlalchemy as sa

import job_radar.ai.claude.runner as claude_runner
import job_radar.analytics.cv_advice as analytics_cv_advice
import job_radar.analytics.dynamics as analytics_dynamics
import job_radar.analytics.periods as analytics_periods
import job_radar.analytics.reports as analytics_reports
import job_radar.config as config
import job_radar.dedup as dedup
import job_radar.demo as jr_demo
import job_radar.models as models
import job_radar.profile.cv as profile_cv
import job_radar.profile.variants as profile_variants
import job_radar.web.app as web_app
import job_radar.web.routes.analytics as routes_analytics


def vacancy(session, created: dt.datetime) -> None:
    session.add(
        models.Opportunity(
            title="Python Developer",
            company=dedup.get_or_create_company(session, "Acme"),
            created_at=created,
        )
    )
    session.commit()


def total(text: str, key: str) -> int:
    return int(re.search(rf'data-total="{key}">(\d+)<', text).group(1))


def last_week() -> analytics_periods.Period:
    return analytics_periods.previous("week", analytics_periods.current("week"))


def test_header_links_to_analytics(client):
    assert '<a href="/analytics" class="nav-link">Analytics</a>' in client.get("/").text


def test_page_opens_on_an_empty_database(client):
    response = client.get("/analytics")
    assert response.status_code == 200
    text = response.text
    assert 'id="analytics-empty"' in text
    assert "counted live" in text
    assert total(text, "new") == 0
    # the current period is the only one in the picker
    assert text.count("?period=") == 0


def test_current_period_is_counted_live(client, session):
    vacancy(session, dt.datetime.now(dt.UTC))
    text = client.get("/analytics").text
    assert 'id="analytics-empty"' not in text
    assert total(text, "new") == 1
    assert "The current period, counted live" in text
    assert analytics_periods.current("week").label + " · now" in text


def test_stored_report_of_a_finished_period(client, session):
    week = last_week()
    vacancy(session, week.bounds()[0] + dt.timedelta(hours=12))
    assert analytics_reports.build_due(session) == [week]
    # arrives later with a date inside the stored week: the report does not move
    vacancy(session, week.bounds()[0] + dt.timedelta(hours=13))
    text = client.get(f"/analytics?period={week.start.isoformat()}").text
    assert "Stored report, built" in text
    assert total(text, "new") == 1
    # the picker offers it, and the current period shows it as the period before
    current = client.get("/analytics").text
    assert f"?period={week.start.isoformat()}" in current
    assert f"Compared with {week.label} (stored)" in current
    assert "1 in the period before" in current


def test_any_day_of_a_period_opens_it(client, session):
    week = last_week()
    vacancy(session, week.bounds()[0] + dt.timedelta(hours=12))
    text = client.get(f"/analytics?period={week.last_day.isoformat()}").text
    assert "No stored report for this period" in text
    assert total(text, "new") == 1


def test_a_bad_or_future_period_shows_the_current_one(client):
    for value in ("nonsense", "2999-01-01"):
        text = client.get(f"/analytics?period={value}").text
        assert "The current period, counted live" in text


def test_dynamics_section_without_data(client):
    text = client.get("/analytics").text
    assert 'id="section-dynamics"' in text
    assert 'id="dynamics-empty"' in text
    assert '<g class="chart-slot' not in text


def test_dynamics_draws_every_number_by_period_and_by_day(client, session):
    now = dt.datetime.now(dt.UTC)
    vacancy(session, now)
    vacancy(session, now - dt.timedelta(days=7))
    text = client.get("/analytics").text
    assert 'id="dynamics-empty"' not in text
    for key in (*analytics_dynamics.SERIES, analytics_dynamics.QUEUE):
        assert f'data-dynamics="{key}"' in text
        assert f'data-dynamics-days="{key}"' in text
    # two periods and seven days for each of the five numbers and the size of the queue
    assert text.count('<g class="chart-slot') == 6 * 2 + 6 * 7
    # the period before is drawn quieter and opens its report; the chosen one is neither
    link = f'<a href="/analytics?period={last_week().start.isoformat()}#section-dynamics">'
    assert text.count(link) == 6
    assert text.count('class="chart-slot chart-muted"') == 6
    assert f"{analytics_periods.current('week').label}, so far: 1 vacancies</title>" in text
    assert f"{last_week().label}: 1 vacancies</title>" in text
    assert 'id="dynamics-table"' in text
    assert 'id="dynamics-unknown"' not in text


def test_dynamics_of_a_past_period_ends_with_it(client, session):
    now = dt.datetime.now(dt.UTC)
    vacancy(session, now)
    vacancy(session, now - dt.timedelta(days=7))
    analytics_reports.build(session, last_week())
    text = client.get(f"/analytics?period={last_week().start.isoformat()}").text
    # drawn from the stored reports: not marked as counted now, unlike the cohort sections
    heading = re.search(r'id="section-dynamics">\s*<h2[^>]*>(.*?)</h2>', text, re.S).group(1)
    assert "counted from the data as it is now" not in heading
    assert text.count("counted from the data as it is now") >= 4
    # one period only: the first vacancy arrived in it, and nothing after it is shown
    assert text.count('<g class="chart-slot') == 6 * 1 + 6 * 7
    assert "#section-dynamics" not in text


def test_dynamics_says_which_decisions_were_not_recorded(client, session):
    now = dt.datetime.now(dt.UTC)
    vacancy(session, now - dt.timedelta(days=14))
    opportunity = session.scalar(sa.select(models.Opportunity))
    session.add(
        models.UserAction(
            opportunity_id=opportunity.id,
            from_state=models.OpportunityState.NEW,
            to_state=models.OpportunityState.IGNORE,
            created_at=now,
        )
    )
    session.commit()
    text = client.get("/analytics").text
    assert 'id="dynamics-unknown"' in text
    decisions = re.search(r'data-dynamics="decisions">(.*?)</figure>', text, re.S).group(1)
    assert decisions.count(": not recorded</title>") == 2
    assert decisions.count('class="chart-label chart-unknown"') == 2


def queue_chart(text: str, days: bool = False) -> str:
    name = "data-dynamics-days" if days else "data-dynamics"
    return re.search(rf'{name}="queue">(.*?)</figure>', text, re.S).group(1)


def test_dynamics_shows_the_size_of_the_queue(client, session):
    now = dt.datetime.now(dt.UTC)
    today = analytics_periods.local_day(now)
    vacancy(session, now)
    vacancy(session, now - dt.timedelta(days=14))
    # last week was recorded on its Wednesday, the week before never
    wednesday = last_week().start + dt.timedelta(days=2)
    session.add(models.QueueSnapshot(day=wednesday, counts={"new": 5}))
    session.commit()
    text = client.get("/analytics").text
    names = re.findall(r"<title>(.*?)</title>", queue_chart(text))
    assert names == [
        f"{analytics_periods.previous('week', last_week()).label}: not recorded",
        f"{last_week().label}, on Wed {wednesday.day}.{wednesday.month:02d}: 5 vacancies",
        f"{analytics_periods.current('week').label}, so far: 2 vacancies",
    ]
    days = re.findall(r"<title>.*?: (.*?)</title>", queue_chart(text, days=True))
    weekday = today.weekday()
    # the days before today were not recorded, today is counted now, the rest is to come
    assert days == ["not recorded"] * weekday + ["2 vacancies"] + ["not yet"] * (6 - weekday)
    assert 'id="dynamics-queue-note"' in text
    assert wednesday.strftime("%d.%m.%Y") in text


def test_queue_points_say_which_day_a_period_was_recorded_on():
    rows = [
        {
            "start": "2026-12-07",
            "end": "2026-12-14",
            "label": "7-13 Dec 2026",
            "finished": True,
            "queue": 4,
            "queue_day": "2026-12-13",
        },
        {
            "start": "2026-12-14",
            "end": "2026-12-21",
            "label": "14-20 Dec 2026",
            "finished": True,
            "queue": 6,
            "queue_day": "2026-12-16",
        },
    ]
    whole, early = routes_analytics.queue_points(rows)
    assert whole.name == "7-13 Dec 2026"
    assert (early.name, early.value) == ("14-20 Dec 2026, on Wed 16.12", 6)


def test_day_points_tell_a_day_to_come_from_a_day_nobody_recorded():
    days = [["2026-12-21", 3], ["2026-12-22", None], ["2026-12-23", 0], ["2026-12-24", None]]
    points = routes_analytics.day_points(days, today=dt.date(2026, 12, 23))
    assert [(p.known, p.pending) for p in points] == [
        (True, False),
        (False, False),
        (True, False),
        (False, True),
    ]
    assert [p.counted for p in points] == [True, False, True, False]


def test_period_points_end_with_the_chosen_period():
    rows = [
        {"start": "2026-12-07", "label": "7-13 Dec 2026", "finished": True, "new": 3},
        {"start": "2026-12-14", "label": "14-20 Dec 2026", "finished": True, "new": None},
        {"start": "2026-12-21", "label": "21-27 Dec 2026", "finished": False, "new": 2},
    ]
    first, unknown, last = routes_analytics.period_points(rows, "new")
    assert (first.axis, first.name, first.value) == ("7.12", "7-13 Dec 2026", 3)
    assert first.href == "/analytics?period=2026-12-07#section-dynamics" and first.muted
    assert (unknown.value, unknown.known) == (0, False)
    assert (last.axis, last.name) == ("21.12", "21-27 Dec 2026, so far")
    assert last.href == "" and not last.muted and last.known


def test_period_points_name_every_second_of_many_and_months_by_name():
    weeks = [
        {"start": f"2026-{month:02d}-01", "label": "x", "finished": True, "new": 0}
        for month in range(1, 13)
    ]
    assert [p.axis for p in routes_analytics.period_points(weeks, "new")] == [
        axis for month in range(2, 13, 2) for axis in ("", f"1.{month:02d}")
    ]
    months = routes_analytics.period_points(weeks[-3:], "new", months=True)
    assert [p.axis for p in months] == ["Oct", "Nov", "Dec"]


def test_day_points_of_a_narrow_chart_name_one_week_and_number_two():
    week = [[f"2026-12-{n}", 0] for n in range(14, 21)]
    assert routes_analytics.day_points(week, narrow=True)[0].axis == "Mon 14"
    two = [[f"2026-12-{n}", 0] for n in range(14, 28)]
    assert [p.axis for p in routes_analytics.day_points(two, narrow=True)][:3] == ["14", "15", "16"]
    assert routes_analytics.day_points(two)[0].axis == "Mon 14"


def test_every_period_of_the_picker_has_stored_periods_for_its_dynamics():
    needed = routes_analytics.PICKER + analytics_dynamics.PERIODS - 1
    assert needed <= analytics_reports.BACKFILL


def test_demo_data_fills_the_page(client, session):
    jr_demo.seed_demo(session)
    built = analytics_reports.build_due(session)
    assert built, "demo vacancies reach back past the current week"
    text = client.get("/analytics").text
    assert 'id="analytics-empty"' not in text
    assert all(f"?period={p.start.isoformat()}" in text for p in built)


def test_period_setting_is_saved_and_changes_the_picker(client, session):
    week = last_week()
    vacancy(session, week.bounds()[0] + dt.timedelta(hours=12))
    analytics_reports.build_due(session)
    text = client.get("/settings").text
    assert 'action="/settings/analytics"' in text
    assert '<option value="week" selected>' in text

    response = client.post("/settings/analytics", data={"period": "month"})
    assert response.status_code == 200
    assert "Analytics period saved." in response.text
    assert '<option value="month" selected>' in response.text
    session.expire_all()
    assert analytics_periods.load_length(session) == "month"

    page = client.get("/analytics").text
    assert analytics_periods.current("month").label + " · now" in page
    # the stored week is kept, but it is not a month: the picker leaves it out
    assert f"?period={week.start.isoformat()}" not in page
    assert "one report per month" in page


def test_an_unknown_period_setting_is_refused(client, session):
    assert client.post("/settings/analytics", data={"period": "year"}).status_code == 422
    assert analytics_periods.load_length(session) == "week"


def test_day_points_name_every_day_of_a_week():
    days = [[f"2026-12-{n}", n] for n in range(14, 21)]
    points = routes_analytics.day_points(days)
    assert [p.axis for p in points] == [
        "Mon 14",
        "Tue 15",
        "Wed 16",
        "Thu 17",
        "Fri 18",
        "Sat 19",
        "Sun 20",
    ]
    assert points[0].name == "Mon 14.12" and points[0].value == 14


def test_day_points_of_a_month_name_only_mondays_and_the_first():
    days = [[f"2026-12-{n:02d}", 0] for n in range(1, 32)]
    points = routes_analytics.day_points(days)
    assert [p.axis for p in points if p.axis] == ["1", "7", "14", "21", "28"]
    assert points[1].name == "Wed 2.12"


def number(text: str, key: str) -> str:
    return re.search(rf'data-applications="{key}">([^<]+)<', text).group(1)


def stage(text: str, key: str) -> int:
    return int(re.search(rf'data-stage="{key}">(\d+)<', text).group(1))


def application(session, company: str, days_ago: float, **extra) -> models.Application:
    row = models.Application(
        company=dedup.get_or_create_company(session, company),
        applied_at=dt.datetime.now(dt.UTC) - dt.timedelta(days=days_ago),
        **extra,
    )
    session.add(row)
    session.commit()
    return row


def test_applications_section_without_applications(client):
    text = client.get("/analytics").text
    assert 'id="section-applications"' in text
    assert number(text, "sent") == "0"
    assert number(text, "median") == "—"
    assert "No application was sent in this period." in text
    assert 'class="funnel"' not in text


def test_applications_section_shows_the_funnel_and_the_table(client, session):
    # a second ago, so it is in the current period whatever the weekday
    application(session, "Acme", 0.00001, role="Backend Engineer")
    answered = application(session, "Globex", 0.00001)
    session.add(
        models.Rejection(
            company_id=answered.company_id,
            source=models.RejectionSource.MANUAL,
            rejected_at=dt.datetime.now(dt.UTC),
        )
    )
    session.commit()
    text = client.get("/analytics").text
    assert (stage(text, "sent"), stage(text, "answered"), stage(text, "interview")) == (2, 1, 0)
    assert "50% of sent" in text
    assert (number(text, "sent"), number(text, "rejected"), number(text, "silent")) == (
        "2",
        "1",
        "1",
    )
    assert number(text, "median") == "0"
    assert "Days to the first answer" in text
    assert '<a href="/applications?company=Acme">Acme</a>' in text
    assert "Backend Engineer" in text
    assert "rejection ·" in text
    assert "waiting 0 days" in text
    assert "Known from" in text and '<td class="text-nowrap muted">mail</td>' in text


def test_applications_of_a_stored_period_are_marked_as_counted_now(client, session):
    week = last_week()
    start, _ = week.bounds(None)
    vacancy(session, start + dt.timedelta(hours=1))
    session.add(
        models.Application(
            company=dedup.get_or_create_company(session, "Acme"),
            applied_at=start + dt.timedelta(hours=2),
        )
    )
    session.commit()
    analytics_reports.build(session, week)
    stored = client.get(f"/analytics?period={week.start.isoformat()}").text
    assert "Stored report" in stored
    assert "counted from the data as it is now" in stored
    assert number(stored, "sent") == "1"
    # the current period is live as a whole, so its section is not marked
    assert "counted from the data as it is now" not in client.get("/analytics").text


def test_funnel_rows_have_the_width_and_the_share_of_the_stage_before():
    rows = routes_analytics.funnel([("a", "Sent", 8), ("b", "Answered", 4), ("c", "Interview", 1)])
    assert [(row.width, row.share, row.of) for row in rows] == [
        (100.0, None, ""),
        (50.0, 50, "sent"),
        (12.5, 25, "answered"),
    ]
    empty = routes_analytics.funnel([("a", "Sent", 0), ("b", "Answered", 0)])
    assert [(row.width, row.share) for row in empty] == [(0.0, None), (0.0, None)]


def test_funnel_rows_carry_the_period_before_and_the_link():
    rows = routes_analytics.funnel(
        [("a", "Sent", 8), ("b", "Answered", 4)],
        {"a": 10, "b": 5},
        lambda key: f"/list/{key}",
    )
    assert [(row.before, row.share_before, row.href) for row in rows] == [
        (10, None, "/list/a"),
        (5, 50, "/list/b"),
    ]


def vacancies_number(text: str, key: str) -> int:
    found = re.search(rf'data-vacancies="{key}">(?:<a [^>]*>)?(\d+)<', text)
    return int(found.group(1))


def state_vacancy(session, title: str, state: models.OpportunityState, created: dt.datetime):
    session.add(
        models.Opportunity(
            title=title,
            company=dedup.get_or_create_company(session, "Acme"),
            state=state,
            created_at=created,
        )
    )
    session.commit()


def test_vacancies_section_shows_the_funnel_with_links_to_the_lists(client, session):
    now = dt.datetime.now(dt.UTC)
    state_vacancy(session, "Auto", models.OpportunityState.AUTO_IGNORE, now)
    state_vacancy(session, "Fresh", models.OpportunityState.NEW, now)
    state_vacancy(session, "Liked", models.OpportunityState.INTERESTED, now)
    state_vacancy(session, "Sent", models.OpportunityState.APPLIED, now)
    text = client.get("/analytics").text
    assert 'id="section-vacancies"' in text
    stages = [stage(text, key) for key in ("arrived", "passed", "reviewed", "interested")]
    assert stages == [4, 3, 2, 2]
    assert "75% of arrived" in text
    assert (vacancies_number(text, "auto_ignored"), vacancies_number(text, "to_review")) == (1, 1)
    assert vacancies_number(text, "ignored") == 0
    start = analytics_periods.current("week").start.isoformat()
    assert f'href="/analytics/vacancies?period={start}&amp;group=interested"' in text
    # the sections follow the funnel: what arrived, then what was sent
    assert text.index('id="section-vacancies"') < text.index('id="section-applications"')


def test_the_list_behind_a_number(client, session):
    now = dt.datetime.now(dt.UTC)
    state_vacancy(session, "Liked one", models.OpportunityState.INTERESTED, now)
    state_vacancy(session, "Sent one", models.OpportunityState.APPLIED, now)
    state_vacancy(session, "Fresh one", models.OpportunityState.NEW, now)
    state_vacancy(session, "Old one", models.OpportunityState.APPLIED, now - dt.timedelta(days=60))
    start = analytics_periods.current("week").start.isoformat()
    text = client.get(f"/analytics/vacancies?period={start}&group=interested").text
    assert "Interested · " + analytics_periods.current("week").label in text
    assert "2 vacancies." in text
    assert "Liked one" in text and "Sent one" in text
    assert "Fresh one" not in text and "Old one" not in text
    assert re.search(r'<a href="/opportunities/\d+">Sent one</a>', text)
    # without a group it lists everything that arrived
    assert "3 vacancies." in client.get(f"/analytics/vacancies?period={start}").text
    empty = client.get(f"/analytics/vacancies?period={start}&group=ignored").text
    assert 'id="vacancies-empty"' in empty


def test_an_unknown_group_is_not_found(client):
    assert client.get("/analytics/vacancies?group=nope").status_code == 404


def test_totals_say_since_when_decisions_are_logged(client, session):
    # no decision logged at all
    assert "which is empty so far" in client.get("/analytics").text
    week = last_week()
    start, _ = week.bounds(None)
    vacancy(session, start + dt.timedelta(hours=1))
    session.add(
        models.UserAction(
            opportunity_id=1,
            from_state=models.OpportunityState.NEW,
            to_state=models.OpportunityState.INTERESTED,
            created_at=start + dt.timedelta(days=2),
        )
    )
    session.commit()
    # the log starts inside last week: that week says so, the current one does not
    assert 'id="log-note"' in client.get(f"/analytics?period={week.start.isoformat()}").text
    current = client.get("/analytics").text
    assert 'id="log-note"' not in current
    assert total(client.get(f"/analytics?period={week.start.isoformat()}").text, "interested") == 1


def source_vacancy(
    session,
    source_type: models.SourceType,
    state: models.OpportunityState,
    created: dt.datetime,
    n: int,
) -> None:
    opportunity = models.Opportunity(
        title=f"Vacancy {n}",
        company=dedup.get_or_create_company(session, "Acme"),
        state=state,
        created_at=created,
    )
    session.add(opportunity)
    session.flush()
    session.add(
        models.SourceRecord(
            source_type=source_type,
            external_id=str(n),
            opportunity_id=opportunity.id,
            first_seen_at=created,
        )
    )
    session.commit()


def source_order(text: str, table: str = "sources-table") -> list[str]:
    body = text.split(f'id="{table}"')[1].split("</table>")[0]
    return re.findall(r'data-source="([^"]+)"', body)


def test_sources_section_without_vacancies(client):
    text = client.get("/analytics").text
    assert 'id="section-sources"' in text
    assert "No vacancy arrived in this period." in text


def test_sources_section_lists_the_sources_and_sorts_by_a_column(client, session):
    now = dt.datetime.now(dt.UTC)
    for n in range(3):
        source_vacancy(
            session, models.SourceType.LINKEDIN_ALERT, models.OpportunityState.NEW, now, n
        )
    source_vacancy(session, models.SourceType.HH, models.OpportunityState.APPLIED, now, 10)
    source_vacancy(session, models.SourceType.HH, models.OpportunityState.IGNORE, now, 11)
    text = client.get("/analytics").text
    # most new vacancies first by default
    assert source_order(text) == ["linkedin", "hh"]
    assert ">LinkedIn</td>" in text and ">hh.ru</td>" in text
    assert '<span data-column="applied_share">50%</span>' in text
    start = analytics_periods.current("week").start.isoformat()
    assert f'href="/analytics?period={start}&amp;sort=applied#section-sources"' in text
    by_applied = client.get(f"/analytics?period={start}&sort=applied").text
    assert source_order(by_applied) == ["hh", "linkedin"]
    # an unknown column falls back to the default
    assert source_order(client.get("/analytics?sort=nope").text) == ["linkedin", "hh"]
    assert "Telegram channels" not in text


def test_sources_show_the_period_before_and_a_source_that_went_silent(client, session):
    week = last_week()
    start, _ = week.bounds(None)
    source_vacancy(
        session,
        models.SourceType.JOBICY,
        models.OpportunityState.NEW,
        start + dt.timedelta(hours=1),
        1,
    )
    source_vacancy(
        session, models.SourceType.HH, models.OpportunityState.NEW, dt.datetime.now(dt.UTC), 2
    )
    text = client.get("/analytics").text
    assert source_order(text) == ["hh", "jobicy"]
    row = text.split('data-source="jobicy"')[1].split("</tr>")[0]
    assert '<span data-column="new">0</span>' in row
    assert '<td class="text-end muted">1</td>' in row


def test_ignore_reasons_section_without_ignored_vacancies(client):
    text = client.get("/analytics").text
    assert 'id="section-ignore_reasons"' in text
    assert "No vacancy of this period is ignored." in text
    assert "Your decisions against Claude" not in text


def test_ignore_reasons_section_shows_the_groups_and_the_disagreements(client, session):
    now = dt.datetime.now(dt.UTC)
    company = dedup.get_or_create_company(session, "Acme")

    def add(title: str, state: models.OpportunityState, **fields) -> models.Opportunity:
        opportunity = models.Opportunity(
            title=title, company=company, state=state, created_at=now, **fields
        )
        session.add(opportunity)
        session.flush()
        return opportunity

    add("Auto one", models.OpportunityState.AUTO_IGNORE, auto_ignore_reason="country: India (Pune)")
    add("Auto two", models.OpportunityState.AUTO_IGNORE, auto_ignore_reason="country: India (Goa)")
    by_hand = add("By hand", models.OpportunityState.IGNORE)
    session.add(
        models.OpportunityNote(
            opportunity_id=by_hand.id,
            company_id=company.id,
            kind=models.NoteKind.STACK,
            detail="Java",
        )
    )
    liked = add("Liked anyway", models.OpportunityState.APPLIED)
    session.add(
        models.ClaudeAnalysis(
            opportunity_id=liked.id,
            state="done",
            model="test",
            prompt_version="1",
            result={"verdict": "skip", "ignore_reason": {"kind": "salary", "detail": ""}},
        )
    )
    session.commit()
    text = client.get("/analytics").text
    assert '<span data-reasons="total">3</span>' in text
    assert re.findall(r'data-reason="([^"]+)"', text) == ["location", "stack"]
    location = text.split('data-reason="location"')[1].split("</tr>")[0]
    assert '<span data-column="share">67%</span>' in location
    assert "India" in location and "· 2" in location
    assert '<span data-origin="rule">2</span> by a rule' in text
    assert '<div class="stat-value" data-disagree="applied_after_skip">1</div>' in text
    assert f'<a href="/opportunities/{liked.id}">Liked anyway</a>' in text
    assert '<div class="stat-value" data-disagree="ignored_after_apply">0</div>' in text


def test_titles_section_without_vacancies(client):
    text = client.get("/analytics").text
    assert 'id="section-titles"' in text
    section = text.split('id="section-titles"')[1]
    assert "Who is wanted" in section
    assert "No vacancy arrived in this period." in section


def test_titles_section_shows_roles_seniority_languages_and_unmatched_titles(client, session):
    now = dt.datetime.now(dt.UTC)
    company = dedup.get_or_create_company(session, "Acme")
    for title, state in [
        ("Senior Python Developer", models.OpportunityState.APPLIED),
        ("Senior Backend Engineer", models.OpportunityState.NEW),
        ("AI Engineer", models.OpportunityState.NEW),
        ("Chef de partie", models.OpportunityState.NEW),
    ]:
        session.add(models.Opportunity(title=title, company=company, state=state, created_at=now))
    session.commit()

    section = client.get("/analytics").text.split('id="section-titles"')[1]
    assert '<span data-titles="total">4</span> vacancies arrived' in section
    backend = section.split('data-role="backend"')[1].split("</tr>")[0]
    assert '<span data-column="count">2</span>' in backend
    assert '<span data-column="share">50.0%</span>' in backend
    assert '<span data-column="went_on">1</span>' in backend
    assert 'style="width: 100.0%"' in backend
    assert 'data-role="ml_ai"' in section and 'data-role="other"' in section
    seniority = section.split('id="titles-seniority"')[1].split("</table>")[0]
    assert 'data-key="senior"' in seniority and "Not stated" in seniority
    languages = section.split('id="titles-languages"')[1].split("</table>")[0]
    assert 'data-key="Python"' in languages
    # nothing arrived before: no trend is claimed
    assert 'id="titles-rising-none"' in section
    other = section.split('id="titles-other"')[1]
    assert "1 title no rule matches" in other and "Chef de partie" in other
    assert "titles.yaml" in other


def described(session, title: str, skills: dict[str, str | None], n: int) -> models.Opportunity:
    """A vacancy of the current period with a description that names these skills."""
    opportunity = models.Opportunity(
        title=title,
        company=dedup.get_or_create_company(session, "Acme"),
        created_at=dt.datetime.now(dt.UTC),
    )
    session.add(opportunity)
    session.flush()
    record = models.SourceRecord(
        source_type=models.SourceType.HIMALAYAS, external_id=f"tech-{n}", opportunity=opportunity
    )
    snapshot = models.JobSnapshot(
        source_record=record, raw_text="text", content_hash=f"tech-{n}", skills_version="test"
    )
    session.add_all([record, snapshot])
    session.flush()
    for name, requirement in skills.items():
        session.add(
            models.OpportunitySkill(
                snapshot_id=snapshot.id,
                opportunity_id=opportunity.id,
                skill=name,
                requirement=requirement,
                source="regex",
            )
        )
    return opportunity


def technologies(session) -> list[models.Opportunity]:
    found = [
        described(session, "Backend Engineer", {"Python": "required", "C++": None}, 1),
        described(session, "Backend Engineer", {"Python": "required", "Kafka": "nice_to_have"}, 2),
        described(session, "Data Engineer", {"Python": None, "Spark": "required"}, 3),
        described(session, "Data Engineer", {"Teamwork": None}, 4),
    ]
    session.add(
        models.Opportunity(
            title="Backend Engineer",
            company=dedup.get_or_create_company(session, "Acme"),
            created_at=dt.datetime.now(dt.UTC),
        )
    )
    session.commit()
    return found


def test_technologies_section_without_descriptions(client, session):
    section = client.get("/analytics").text.split('id="section-technologies"')[1]
    assert "Technologies" in section
    assert "No vacancy arrived in this period." in section

    vacancy(session, dt.datetime.now(dt.UTC))
    section = client.get("/analytics").text.split('id="section-technologies"')[1]
    assert 'id="technologies-none"' in section
    assert "has a description that was read" in section


def test_technologies_section_shows_demand_with_links_to_the_vacancies(
    client, session, profile_path
):
    profile_path.write_text("known: [Python]\nlearnable: [Kafka]\n")
    technologies(session)
    start = analytics_periods.current("week").start.isoformat()

    section = client.get("/analytics").text.split('id="section-technologies"')[1]
    assert '<span data-technologies="total">4</span> of the' in section
    assert '<span data-technologies="arrived">5</span> vacancies' in section
    top = section.split('id="technologies-top"')[1].split("</table>")[0]
    python = top.split('data-technology="Python"')[1].split("</tr>")[0]
    link = f"/analytics/technologies?period={start}&amp;technology=Python"
    assert f'<a href="{link}" data-column="count">3</a>' in python
    assert f'<a href="{link}&amp;requirement=required" data-column="required">2</a>' in python
    assert '<span data-column="share">75.0%</span>' in python
    assert 'style="width: 100.0%"' in python
    assert '<span class="pill pill-known">known</span>' in python
    kafka = top.split('data-technology="Kafka"')[1].split("</tr>")[0]
    assert '<span class="pill pill-learnable">learnable</span>' in kafka
    assert f'{link.replace("Python", "Kafka")}&amp;requirement=nice_to_have"' in kafka
    # a name is a part of the link: it is written so that it survives
    assert "technology=C%2B%2B" in top
    assert "not listed" in top.split('data-technology="Spark"')[1].split("</tr>")[0]
    # a soft skill is no technology: it is listed apart
    assert "Teamwork" not in top
    languages = section.split('data-category="language"')[1].split("</details>")[0]
    assert 'data-technology="Python"' in languages and 'data-technology="Kafka"' not in languages
    assert 'data-technology="Teamwork"' in section.split('data-category="soft_skill"')[1]
    # nothing arrived before: no trend is claimed
    assert 'id="technologies-trend-none"' in section


def test_technologies_section_by_role(client, session):
    technologies(session)
    start = analytics_periods.current("week").start.isoformat()

    section = client.get("/analytics").text.split('id="section-technologies"')[1]
    roles = section.split('id="technologies-roles"')[1].split("</nav>")[0]
    assert f'href="/analytics?period={start}&amp;role=data_engineer#section-technologies"' in roles
    assert 'class="active" aria-current="true">All roles' in roles
    assert "Backend <span" in roles and "Data Engineer <span" in roles

    text = client.get(f"/analytics?period={start}&role=data_engineer").text
    section = text.split('id="section-technologies"')[1]
    assert '<span data-technologies="total">2</span> of the' in section
    top = section.split('id="technologies-top"')[1].split("</table>")[0]
    assert 'data-technology="Spark"' in top and 'data-technology="Kafka"' not in top
    assert "technology=Spark&amp;role=data_engineer" in top
    roles = section.split('id="technologies-roles"')[1].split("</nav>")[0]
    assert 'class="active" aria-current="true">Data Engineer' in roles
    # the other sections are not narrowed
    assert '<span data-titles="total">5</span>' in text
    # a role that is not one is no filter
    assert '<span data-technologies="total">4</span>' in client.get("/analytics?role=nope").text


def test_technologies_section_shows_trends_and_pairs(client, session):
    now = dt.datetime.now(dt.UTC)
    n = 0
    for skills, weeks_ago, times in [
        (["Rust", "Kafka", "Go"], 0, 3),
        (["Go"], 0, 3),
        (["Java", "Go"], 1, 6),
    ]:
        for _ in range(times):
            n += 1
            one = described(session, "Backend Engineer", dict.fromkeys(skills), n)
            one.created_at = now - dt.timedelta(weeks=weeks_ago)
    session.commit()
    start = analytics_periods.current("week").start.isoformat()

    section = client.get("/analytics").text.split('id="section-technologies"')[1]
    rising = section.split('id="technologies-rising"')[1].split("</ul>")[0]
    assert 'data-technology="Rust"' in rising and 'data-technology="Go"' not in rising
    falling = section.split('id="technologies-falling"')[1].split("</ul>")[0]
    assert 'data-technology="Java"' in falling
    assert "New in the top 10" in section
    headline = section.split('id="technologies-new"')[1].split("</p>")[0]
    assert "Kafka" in headline and "Rust" in headline and "Java" not in headline
    pairs = section.split('id="technologies-pairs"')[1].split("</table>")[0]
    link = f"/analytics/technologies?period={start}&amp;technology=Kafka&amp;with=Rust"
    assert f'<a href="{link}">3</a>' in pairs
    # Go is in every description: it goes with everything
    assert "Go" not in pairs


def test_technology_list_page(client, session):
    first, second, third, _ = technologies(session)
    start = analytics_periods.current("week").start.isoformat()

    text = client.get(f"/analytics/technologies?period={start}&technology=Python").text
    assert "<h1>Python" in text and "3 vacancies." in text
    for one in (first, second, third):
        assert f'href="/opportunities/{one.id}"' in text
    assert text.count("<td>required</td>") == 2 and "<td>named</td>" in text
    required = client.get(
        f"/analytics/technologies?period={start}&technology=Python&requirement=required"
    ).text
    assert "2 vacancies." in required and f'href="/opportunities/{third.id}"' not in required
    by_role = client.get(
        f"/analytics/technologies?period={start}&technology=Python&role=data_engineer"
    ).text
    assert "1 vacancy." in by_role and "Data Engineer" in by_role
    together = client.get(
        f"/analytics/technologies?period={start}&technology=Python&with=C%2B%2B"
    ).text
    assert "1 vacancy." in together and "Python + C++" in together
    # another name of the dictionary opens the same list
    assert "<h1>PostgreSQL" in client.get("/analytics/technologies?technology=postgres").text
    assert 'id="vacancies-empty"' in client.get("/analytics/technologies?technology=Rust").text


def test_technology_list_page_of_something_unknown(client):
    assert client.get("/analytics/technologies?technology=Nope").status_code == 404
    assert client.get("/analytics/technologies").status_code == 404
    bad = "/analytics/technologies?technology=Python"
    assert client.get(f"{bad}&requirement=maybe").status_code == 404
    assert client.get(f"{bad}&role=nope").status_code == 404
    assert client.get(f"{bad}&with=Nope").status_code == 404


def test_learning_section_without_descriptions(client, session):
    section = client.get("/analytics").text.split('id="section-learning"')[1]
    assert "What to learn" in section
    assert 'id="learning-none"' in section

    vacancy(session, dt.datetime.now(dt.UTC))
    assert 'id="learning-none"' in client.get("/analytics").text


def test_learning_section_shows_the_ranking_with_its_parts(client, session, profile_path):
    profile_path.write_text("known: [Python]\nlearnable: [Kafka]\n")
    technologies(session)

    section = client.get("/analytics").text.split('id="section-learning"')[1]
    table = section.split('id="learning-ranking"')[1].split("</table>")[0]
    names = re.findall(r'<tr data-technology="([^"]+)"', table)
    # Spark would unlock a vacancy, Kafka is learnable, Python is known
    assert names == ["Spark", "Kafka", "C++"]
    spark = table.split('data-technology="Spark"')[1].split("</tr>")[0]
    assert '<span data-column="points">60.0</span>' in spark
    assert '<span data-column="share">25.0%</span>' in spark
    assert '<span data-column="unlock">1</span>' in spark
    assert 'style="width: 100.0%"' in spark and "not listed" in spark
    kafka = table.split('data-technology="Kafka"')[1].split("</tr>")[0]
    assert '<span data-column="points">25.0</span>' in kafka
    assert '<span class="pill pill-learnable">learnable</span>' in kafka
    # the formula is on the page, with its numbers
    formula = section.split('id="learning-formula"')[1].split("</p>")[0]
    assert "(share + 2 × would unlock) × trend × level" in formula  # noqa: RUF001
    assert "1.25" in formula and "0.75" in formula and "0.4" in formula
    best = section.split('id="learning-best"')[1].split("</p>")[0]
    assert "Spark" in best and "1 vacancy" in best
    assert 'id="learning-no-profile"' not in section
    # nothing was counted in the period before: nothing is called new
    assert "learning-new" not in section and 'id="learning-gone"' not in section


def test_learning_section_says_what_is_new_against_the_period_before(client, session):
    now = dt.datetime.now(dt.UTC)
    for n, (skill, weeks_ago) in enumerate([("Kafka", 0), ("Go", 0), ("Go", 1), ("Rust", 1)]):
        one = described(session, "Backend Engineer", {skill: None}, n)
        one.created_at = now - dt.timedelta(weeks=weeks_ago)
    session.commit()

    section = client.get("/analytics").text.split('id="section-learning"')[1]
    table = section.split('id="learning-ranking"')[1].split("</table>")[0]
    kafka = table.split('data-technology="Kafka"')[1].split("</tr>")[0]
    assert 'class="learning-new"' in kafka
    assert "learning-new" not in table.split('data-technology="Go"')[1].split("</tr>")[0]
    gone = section.split('id="learning-gone"')[1].split("</p>")[0]
    assert "Rust" in gone and "Go" not in gone
    # without a profile nothing is known: the page says so
    assert 'id="learning-no-profile"' in section and 'href="/profile"' in section


def advice(session, period: analytics_periods.Period, data: dict) -> None:
    session.add(
        models.AnalyticsReport(
            period_start=period.start, period_end=period.end, kind="advice", data=data
        )
    )
    session.commit()


def test_learning_section_shows_the_conclusion_by_claude(client, session):
    week = last_week()
    one = described(session, "Backend Engineer", {"Kafka": "required", "Rust": None}, 1)
    one.created_at = week.bounds()[0] + dt.timedelta(hours=12)
    recommendations = [
        {"technology": "Kafka", "why": "Every vacancy asks.", "step": "weeks", "cv": "Queues."},
        {"technology": "Rust", "why": "Named often.", "step": "months", "cv": ""},
    ]
    done = {
        "state": "done",
        "summary": "Kafka first.",
        "recommendations": recommendations,
        "model": "sonnet",
        "prompt_version": "1",
        "cost_usd": 0.0412,
        "attempts": 1,
    }
    advice(session, week, done)
    before = analytics_periods.previous("week", week)
    advice(session, before, {"state": "done", "recommendations": [{"technology": "Rust"}]})

    text = client.get(f"/analytics?period={week.start.isoformat()}").text
    block = text.split('id="learning-advice"')[1].split("</section>")[0]
    assert "Kafka first." in block
    kafka = block.split('data-recommendation="Kafka"')[1].split("</li>")[0]
    assert "Every vacancy asks." in kafka and "a step of weeks" in kafka
    assert "In the CV: Queues." in kafka
    # not recommended in the period before
    assert 'class="learning-new"' in kafka
    rust = block.split('data-recommendation="Rust"')[1].split("</li>")[0]
    assert "learning-new" not in rust and "In the CV" not in rust
    assert "sonnet" in block and "prompt 1" in block and "$0.04" in block


def test_learning_section_says_when_there_is_no_conclusion(client, session):
    week = last_week()
    one = described(session, "Backend Engineer", {"Kafka": "required"}, 1)
    one.created_at = week.bounds()[0] + dt.timedelta(hours=12)
    described(session, "Backend Engineer", {"Kafka": "required"}, 2)
    session.commit()

    current = client.get("/analytics").text.split('id="learning-advice"')[1]
    assert "once the period is over" in current.split("</section>")[0]
    finished = f"/analytics?period={week.start.isoformat()}"
    assert 'id="learning-advice-none"' in client.get(finished).text

    advice(session, week, {"state": "failed", "error": "no answer in 600 s", "attempts": 2})
    block = client.get(finished).text.split('id="learning-advice"')[1].split("</section>")[0]
    assert "no answer in 600 s" in block and "2 of 3" in block
    assert "tried again at the next sync" in block


def test_calibration_section_without_applications(client):
    section = client.get("/analytics").text.split('id="section-calibration"')[1]
    assert "Do the scores predict the answer" in section
    assert 'id="calibration-none"' in section


def test_calibration_section_shows_bands_and_a_reading(client, session):
    sent = dt.datetime.now(dt.UTC) - dt.timedelta(days=30)
    for n in range(12):
        company = dedup.get_or_create_company(session, f"Company {n}")
        one = models.Opportunity(title="Backend Engineer", company=company, score=8.5)
        session.add(one)
        session.flush()
        session.add(models.Application(company=company, applied_at=sent, opportunity_id=one.id))
        if n < 3:
            session.add(
                models.Rejection(
                    company=company,
                    source=models.RejectionSource.MANUAL,
                    rejected_at=sent + dt.timedelta(days=1),
                )
            )
    session.commit()

    section = client.get("/analytics").text.split('id="section-calibration"')[1]
    section = section.split("</section>")[0]
    assert '<span data-calibration="sent">12</span> applications' in section
    score = section.split('data-measure="score"')[1].split("</table>")[0]
    top = score.split('data-band="top"')[1].split("</tr>")[0]
    assert '<td class="text-end">12</td>' in top
    assert 'data-column="answered">25.0%</span>' in top
    # a band without applications has no share
    assert "Not enough data" in score.split('data-band="low"')[1].split("</tr>")[0]
    reading = section.split('data-reading="score"')[1].split("</p>")[0]
    assert "fewer than two bands have 10 applications" in reading
    # nothing was analysed by Claude
    assert "0 with it" in section.split('data-measure="match"')[1].split("</h3>")[0]


CV = "# Alex\n\nPython developer: FastAPI and Postgres.\n"


def asked(session) -> list[models.Opportunity]:
    """Three described vacancies of the current period."""
    found = [
        described(
            session, "Backend Engineer", {"Python": "required", "Redis": "required", "Go": None}, n
        )
        for n in range(1, 4)
    ]
    session.commit()
    return found


def test_cv_section_says_when_there_is_no_cv(client, session):
    asked(session)
    section = client.get("/analytics").text.split('id="section-cv"')[1]
    assert "Your CV against the market" in section
    assert 'id="cv-none"' in section and "JOB_RADAR_CV_PATH" in section
    assert 'id="cv-coverage"' not in section


def test_cv_section_without_described_vacancies(client, session, cv_path):
    cv_path.write_text(CV)
    section = client.get("/analytics").text.split('id="section-cv"')[1]
    assert 'id="cv-nothing"' in section and 'id="cv-none"' not in section


def test_cv_section_shows_what_is_asked_and_not_in_the_cv(client, session, cv_path, profile_path):
    cv_path.write_text(CV)
    profile_path.write_text("known: [Python, Redis]\nblockers: [Java]\n")
    found = asked(session)
    for vacancy_ in found[:2]:
        session.add(
            models.ClaudeAnalysis(
                opportunity_id=vacancy_.id,
                state="done",
                model="sonnet",
                prompt_version="1",
                result={"cv_keywords": ["event-driven", "Postgres"]},
            )
        )
    session.commit()

    section = client.get("/analytics").text.split('id="section-cv"')[1]
    coverage = section.split('id="cv-coverage"')[1].split("</p>")[0]
    # Python, Redis and Go were asked; the CV names Python
    assert '<span data-cv="named">1</span> of the 3' in coverage
    assert 'href="/profile#cv-check"' in coverage
    easy = section.split('id="cv-easy"')[1].split("</table>")[0]
    assert re.findall(r'<tr data-technology="([^"]+)"', easy) == ["Redis"]
    assert '<span data-column="share">100.0%</span>' in easy
    start = analytics_periods.current("week").start.isoformat()
    assert f'href="/analytics/technologies?period={start}&amp;technology=Redis"' in easy
    lacking = section.split('id="cv-lacking"')[1].split("</table>")[0]
    assert re.findall(r'<tr data-technology="([^"]+)"', lacking) == ["Go"]
    assert "not listed" in lacking
    keywords = section.split('id="cv-keywords"')[1].split("</ul>")[0]
    assert re.findall(r'data-keyword="([^"]+)"', keywords) == ["event-driven"]
    # Postgres came twice and is in the CV
    assert 'id="cv-keywords-in"' in section
    # the CV names FastAPI and PostgreSQL, and nothing asked for them
    rare = section.split('id="cv-rare"')[1].split("</p>")[0]
    assert "FastAPI" in rare and "PostgreSQL" in rare and "Python" not in rare.split("<span")[0]


def test_cv_section_follows_the_file(client, session, cv_path, profile_path):
    cv_path.write_text(CV)
    profile_path.write_text("known: [Python, Redis]\n")
    asked(session)
    assert 'id="cv-easy"' in client.get("/analytics").text
    cv_path.write_text(CV + "\nRedis as a cache.\n")
    section = client.get("/analytics").text.split('id="section-cv"')[1]
    assert 'id="cv-easy"' not in section and 'id="cv-easy-none"' in section


CV_ADVICE = {
    "summary": "The CV hides Redis.",
    "changes": [
        {
            "kind": "add",
            "where": "Skills",
            "quote": "Redis",
            "advice": "Add Redis to the skills.",
            "reason": "All three vacancies require it.",
        },
        {
            "kind": "reword",
            "where": "Summary",
            "quote": "Python developer: FastAPI and Postgres.",
            "advice": "Python developer: FastAPI and PostgreSQL.",
            "reason": "The vacancies write PostgreSQL.",
        },
        {
            "kind": "shorten",
            "where": "",
            "quote": "Led twelve people.",
            "advice": "x",
            "reason": "",
        },
    ],
}


class Gated(claude_fakes.FakeRunner):
    """A fake Claude that answers only once the test opens the gate."""

    def __init__(self, replies):
        super().__init__(replies)
        self.gate = threading.Event()

    def run(self, prompt, **options):
        self.gate.wait(5)
        return super().run(prompt, **options)


@pytest.fixture
def asking(engine, database_url, tmp_path):
    """The web client of an app that has a (fake) Claude to ask, and that Claude."""
    runner = Gated([])
    settings = config.Settings(
        database_url=database_url,
        capture_debug_dir=tmp_path / "debug",
        profile=tmp_path / "profile.yaml",
        cv_path=tmp_path / "cv.md",
        cv_dir=tmp_path / "cvs",
    )
    app = web_app.create_app(settings, start_worker=False, claude_runner=runner)
    with fastapi_testclient.TestClient(app) as client:
        yield client, runner


def advice_block(page: str) -> str:
    return page.split('id="cv-advice"')[1].split("</section>")[0]


def test_cv_advice_cannot_be_asked_without_claude(client, session, cv_path):
    cv_path.write_text(CV)
    asked(session)
    block = advice_block(client.get("/analytics").text)
    assert 'data-state="none"' in block and 'id="cv-advice-none"' in block
    # Claude Code is not installed here: no button, and a press starts nothing
    assert 'id="cv-advice-ask"' not in block and "not installed" in block
    again = client.post("/analytics/cv/advice", data={"period": ""}).text
    assert 'data-state="none"' in again
    assert client.app.state.advice_job.state == "idle"


def test_cv_advice_is_asked_by_the_button_and_shown_when_written(
    asking, session, cv_path, profile_path
):
    client, runner = asking
    cv_path.write_text(CV)
    profile_path.write_text("known: [Python, Redis]\n")
    asked(session)
    runner.replies.append(claude_runner.Reply("", CV_ADVICE, None, 0.07))
    block = advice_block(client.get("/analytics").text)
    assert 'id="cv-advice-ask"' in block and "Ask Claude now" in block
    assert "from the numbers so far" in block

    pressed = client.post("/analytics/cv/advice", data={"period": ""}).text
    # the run goes on in the background and the block polls itself
    assert 'data-state="running"' in pressed and 'hx-trigger="every 3s"' in pressed
    assert 'id="cv-advice-ask"' not in pressed
    start = analytics_periods.current("week").start.isoformat()
    assert f'hx-get="/analytics/cv/advice?period={start}"' in pressed
    # a second press while it runs starts nothing
    client.post("/analytics/cv/advice", data={"period": ""})
    runner.gate.set()
    client.app.state.advice_job.wait(5)
    assert len(runner.calls) == 1 and CV.strip() in runner.calls[0]["prompt"]

    done = client.get(f"/analytics/cv/advice?period={start}").text
    assert 'data-state="done"' in done and "hx-trigger" not in done
    assert "The CV hides Redis." in done
    assert re.findall(r'data-change="(\w+)"', done) == ["add", "reword"]
    assert "Python developer: FastAPI and PostgreSQL." in done
    assert 'id="cv-advice-dropped"' in done and "1 change that quoted something else" in done
    # the period is still running
    assert 'id="cv-advice-partial"' in done and 'id="cv-advice-stale"' not in done
    assert "Ask again for the CV as it is now" in done and "$0.07" in done
    # the page shows the same block, and the Profile page leads to it
    assert "The CV hides Redis." in advice_block(client.get("/analytics").text)
    link = client.get("/profile").text.split('id="cv-advice-link"')[1].split("</p>")[0]
    assert f'href="/analytics?period={start}#cv-advice"' in link and "older version" not in link


def test_cv_advice_says_when_the_cv_has_changed_since(asking, session, cv_path):
    client, runner = asking
    runner.gate.set()
    cv_path.write_text(CV)
    asked(session)
    runner.replies.append(claude_runner.Reply("", CV_ADVICE, None, None))
    client.post("/analytics/cv/advice", data={"period": ""})
    client.app.state.advice_job.wait(5)
    old = profile_cv.load(cv_path).digest

    cv_path.write_text(CV + "\nRedis as a cache.\n")
    block = advice_block(client.get("/analytics").text)
    stale = block.split('id="cv-advice-stale"')[1].split("</p>")[0]
    assert old in stale
    assert "older version" in client.get("/profile").text.split('id="cv-advice-link"')[1]


def test_cv_advice_says_why_a_run_stored_nothing(asking, session, cv_path):
    client, runner = asking
    runner.gate.set()
    cv_path.write_text(CV)
    asked(session)
    runner.replies.append(claude_runner.ClaudeError("Claude usage limit reached"))
    client.post("/analytics/cv/advice", data={"period": ""})
    client.app.state.advice_job.wait(5)
    block = advice_block(client.get("/analytics").text)
    assert 'data-state="none"' in block
    assert "usage limit is reached" in block.split('id="cv-advice-note"')[1]

    # another failure is stored and shown as one, with the button to try again
    runner.replies.append(claude_runner.ClaudeError("boom"))
    client.post("/analytics/cv/advice", data={"period": ""})
    client.app.state.advice_job.wait(5)
    block = advice_block(client.get("/analytics").text)
    assert 'data-state="failed"' in block and "boom" in block
    assert 'id="cv-advice-note"' not in block and "Ask now" in block


def test_cv_advice_says_when_claude_is_switched_off(engine, database_url, tmp_path, session):
    (tmp_path / "cv.md").write_text(CV)
    asked(session)
    settings = config.Settings(
        database_url=database_url,
        capture_debug_dir=tmp_path / "debug",
        profile=tmp_path / "profile.yaml",
        cv_path=tmp_path / "cv.md",
        claude_worker=False,
    )
    app = web_app.create_app(settings, start_worker=False, claude_runner=Gated([]))
    with fastapi_testclient.TestClient(app) as client:
        block = advice_block(client.get("/analytics").text)
    assert 'id="cv-advice-ask"' not in block and "switched off" in block


BACKEND_CV = "# Alex\n\nBackend developer: Python, FastAPI and Redis.\n"
DATA_CV = "# Alex\n\nData engineer: Airflow and Spark.\n"


def two_cvs(cv_dir) -> None:
    (cv_dir / "backend.md").write_text(BACKEND_CV)
    (cv_dir / "data.md").write_text(DATA_CV)


def cv_switch(page: str) -> list[tuple[str, bool]]:
    """The row of CV names of the section: each name with whether it is the chosen one."""
    found = re.search(r'<nav class="desc-switch mb-2" id="cv-switch".*?</nav>', page, re.S)
    if found is None:
        return []
    return [
        (name, 'class="active"' in link)
        for link, name in re.findall(r'(<a [^>]*data-cv="([^"]*)"[^>]*>)', found[0])
    ]


def test_one_cv_has_no_row_of_names(client, session, cv_path):
    cv_path.write_text(CV)
    asked(session)
    page = client.get("/analytics").text
    assert cv_switch(page) == [] and 'id="cv-advice-cv"' not in page


def test_the_cv_section_is_about_the_cv_picked(client, session, cv_dir):
    two_cvs(cv_dir)
    asked(session)
    page = client.get("/analytics").text
    assert cv_switch(page) == [("backend", True), ("data", False)]
    section = page.split('id="section-cv"')[1].split("</section>")[0]
    # the default one names Redis and Python: neither is missing
    assert 'data-technology="Redis"' not in section
    start = analytics_periods.current("week").start.isoformat()
    assert f'href="/analytics?period={start}&amp;cv=data#section-cv"' in section
    assert re.search(r'id="cv-advice-cv">[^<]*backend<', section)

    picked = client.get("/analytics?cv=data").text
    assert cv_switch(picked) == [("backend", False), ("data", True)]
    section = picked.split('id="section-cv"')[1].split("</section>")[0]
    # the data CV names none of what the three vacancies ask for
    assert 'data-technology="Redis"' in section and 'data-technology="Python"' in section
    assert re.search(r'id="cv-advice-cv">[^<]*data<', section)
    assert "written only when you ask" in section
    # a name no file has: the default one
    assert cv_switch(client.get("/analytics?cv=nope").text) == [("backend", True), ("data", False)]


def test_cv_advice_is_asked_and_kept_per_cv(asking, session, cv_dir, profile_path):
    client, runner = asking
    runner.gate.set()
    two_cvs(cv_dir)
    profile_path.write_text("known: [Python, Redis]\n")
    asked(session)
    answer = {
        "summary": "The data CV does not name Redis.",
        "changes": [dict(CV_ADVICE["changes"][0])],
    }
    runner.replies.append(claude_runner.Reply("", answer, None, None))
    start = analytics_periods.current("week").start.isoformat()

    block = advice_block(client.get("/analytics?cv=data").text)
    assert '<input type="hidden" name="cv" value="data">' in block
    client.post("/analytics/cv/advice", data={"period": "", "cv": "data"})
    client.app.state.advice_job.wait(5)
    # Claude read the CV picked, not the default one
    assert DATA_CV.strip() in runner.calls[0]["prompt"]
    assert BACKEND_CV.strip() not in runner.calls[0]["prompt"]

    done = client.get(f"/analytics/cv/advice?period={start}&cv=data").text
    assert 'data-state="done"' in done and "The data CV does not name Redis." in done
    assert 'id="cv-advice-written-for"' not in done
    assert "The data CV" in advice_block(client.get("/analytics?cv=data").text)
    # the default CV has no advice of its own yet, and the Profile page links to none
    default = advice_block(client.get("/analytics").text)
    assert 'data-state="none"' in default and "The data CV" not in default
    assert '<input type="hidden" name="cv"' not in default
    assert 'id="cv-advice-link"' not in client.get("/profile").text

    # the default one is asked on its own and both are kept
    runner.replies.append(claude_runner.Reply("", CV_ADVICE | {"summary": "Backend."}, None, None))
    client.post("/analytics/cv/advice", data={"period": ""})
    client.app.state.advice_job.wait(5)
    assert BACKEND_CV.strip() in runner.calls[1]["prompt"]
    assert "Backend." in advice_block(client.get("/analytics").text)
    assert "The data CV" in advice_block(client.get("/analytics?cv=data").text)
    kinds = sorted(
        row.kind
        for row in session.query(models.AnalyticsReport)
        if row.kind.startswith("cv_advice")
    )
    assert kinds == ["cv_advice", analytics_cv_advice.kind_of("data")]
    assert all(len(kind) <= 32 for kind in kinds)


def test_a_run_for_one_cv_is_not_shown_as_running_for_another(asking, session, cv_dir):
    client, runner = asking
    two_cvs(cv_dir)
    asked(session)
    runner.replies.append(claude_runner.ClaudeError("Claude usage limit reached"))
    pressed = client.post("/analytics/cv/advice", data={"period": "", "cv": "data"}).text
    assert 'data-state="running"' in pressed and "&amp;cv=data" in pressed
    assert 'data-state="running"' not in advice_block(client.get("/analytics").text)
    runner.gate.set()
    client.app.state.advice_job.wait(5)
    # what the run said belongs to the CV it was for
    assert 'id="cv-advice-note"' in advice_block(client.get("/analytics?cv=data").text)
    assert 'id="cv-advice-note"' not in advice_block(client.get("/analytics").text)


def test_cv_advice_says_when_it_was_written_for_another_default(asking, session, cv_dir):
    client, runner = asking
    runner.gate.set()
    two_cvs(cv_dir)
    asked(session)
    runner.replies.append(
        claude_runner.Reply(
            "",
            CV_ADVICE
            | {
                "changes": [
                    {
                        "kind": "reword",
                        "where": "",
                        "quote": "Backend developer",
                        "advice": "x",
                        "reason": "",
                    }
                ]
            },
            None,
            None,
        )
    )
    client.post("/analytics/cv/advice", data={"period": ""})
    client.app.state.advice_job.wait(5)
    assert 'id="cv-advice-written-for"' not in advice_block(client.get("/analytics").text)
    # another CV becomes the default one: the stored advice is still about the first
    profile_variants.save_marks(session, profile_variants.Marks(default="data"))
    block = advice_block(client.get("/analytics").text)
    assert "<b>backend</b>" in block.split('id="cv-advice-written-for"')[1].split("</p>")[0]
    assert 'id="cv-advice-stale"' in block

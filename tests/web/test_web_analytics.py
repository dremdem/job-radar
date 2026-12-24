"""Tests for the Analytics page and its setting: the page opens empty and with data, shows
the stored report of a finished period next to a live current one, and the period chosen
in Settings changes the picker (docs/analytics.md).
"""

import datetime as dt
import re

import job_radar.analytics.periods as analytics_periods
import job_radar.analytics.reports as analytics_reports
import job_radar.dedup as dedup
import job_radar.demo as jr_demo
import job_radar.models as models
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


def test_chart_has_a_bar_per_day_with_a_tooltip_and_a_table(client, session):
    vacancy(session, dt.datetime.now(dt.UTC))
    text = client.get("/analytics").text
    assert text.count('class="chart-slot"') == 7
    assert text.count('class="chart-bar"') == 1
    assert ": 1 vacancies</title>" in text
    assert "<summary>Table</summary>" in text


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

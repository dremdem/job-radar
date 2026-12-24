"""Tests for the analytics by the CV sent: the section Which CV gets answers
(docs/analytics.md#which-cv-gets-answers), the split of the Applications section and the
rule that a match counts only with the CV that went out
(docs/analytics.md#do-the-scores-predict-the-answer).
"""

import datetime as dt
import itertools
import re

import job_radar.analytics.applications as analytics_applications
import job_radar.analytics.calibration as analytics_calibration
import job_radar.analytics.cv_variants as analytics_cv_variants
import job_radar.analytics.periods as analytics_periods
import job_radar.analytics.reports as analytics_reports
import job_radar.dedup as dedup
import job_radar.models as models

WEEK = analytics_periods.Period(dt.date(2026, 12, 7), dt.date(2026, 12, 14))
NOW = dt.datetime(2026, 12, 24, 5, tzinfo=dt.UTC)
SENT = dt.datetime(2026, 12, 8, 9, tzinfo=dt.UTC)
_ids = itertools.count(1)


def apply(
    session,
    cv: str | None = None,
    *,
    answer: str | None = None,
    sent: dt.datetime = SENT,
    times: int = 1,
    analyses: tuple[tuple[str | None, int], ...] = (),
) -> None:
    """``times`` vacancies marked applied, each of a company of its own, with this CV on
    record; ``answer``: ``rejection``, ``interview`` or none; ``analyses``: the CV each
    analysis by Claude read and the match it gave, oldest first."""
    for _ in range(times):
        company = dedup.get_or_create_company(session, f"Company {next(_ids)}")
        vacancy = models.Opportunity(
            title="Backend Engineer",
            company=company,
            score=7.0,
            state=models.OpportunityState.APPLIED,
            state_changed_at=sent,
            cv_sent=cv,
        )
        session.add(vacancy)
        session.flush()
        for read, match in analyses:
            session.add(
                models.ClaudeAnalysis(
                    opportunity_id=vacancy.id,
                    state="done",
                    model="sonnet",
                    prompt_version="1",
                    result={"verdict": "apply", "match": match},
                    cv_variant=read,
                )
            )
        after = sent + dt.timedelta(days=2)
        if answer == "rejection":
            session.add(
                models.Rejection(
                    company=company, source=models.RejectionSource.MANUAL, rejected_at=after
                )
            )
        elif answer == "interview":
            session.add(models.CompanyEvent(company_id=company.id, kind="interview", at=after))


def build(session, period: analytics_periods.Period = WEEK) -> dict:
    session.commit()
    return analytics_cv_variants.build(session, period, dt.UTC, NOW)


def test_applications_by_the_cv_sent(session):
    apply(session, "backend", answer="rejection", times=2)
    apply(session, "backend", times=23)
    apply(session, "data", answer="interview", times=6)
    apply(session, "data", times=24)
    apply(session, "full", answer="rejection", times=3)
    # found in the mail, or sent before the record was kept
    apply(session, None, answer="rejection", times=4)
    # after the period
    apply(session, "backend", sent=NOW - dt.timedelta(days=3), times=2)

    data = build(session)
    assert (data["sent"], data["young"], data["recorded"]) == (62, 0, 58)
    assert [
        (row["cv"], row["applications"], row["answered"], row["interview"], row["enough"])
        for row in data["rows"]
    ] == [("data", 30, 6, 6, True), ("backend", 25, 2, 0, True), ("full", 3, 3, 0, False)]
    data_row, backend, full = data["rows"]
    assert (data_row["answered_share"], data_row["interview_share"]) == (20.0, 20.0)
    assert (backend["answered_share"], backend["interview_share"]) == (8.0, 0.0)
    # three applications are not a share
    assert full["answered_share"] is None and full["interview_share"] is None
    assert data["unknown"]["cv"] is None and data["unknown"]["applications"] == 4
    assert data["differs"] is True
    assert data["reading"] == "data is answered 2.5 times as often as backend: 20.0% against 8.0%."
    # the period they were sent in: too young to have an answer, not counted, on record
    later = build(session, analytics_periods.Period(dt.date(2026, 12, 21), dt.date(2026, 12, 28)))
    assert (later["sent"], later["young"], later["recorded"]) == (62, 2, 60)
    assert later["rows"] == data["rows"]


def rows(*counts: tuple[str, int, int]) -> list[dict]:
    """Rows of the section from (CV, applications, answered)."""
    return [
        analytics_cv_variants._row(name, [])
        | {
            "applications": applications,
            "answered": answered,
            "answered_share": round(100 * answered / applications, 1),
            "enough": applications >= analytics_cv_variants.MIN_APPLICATIONS,
        }
        for name, applications, answered in counts
    ]


def test_under_two_times_is_not_called_a_difference():
    differs, text = analytics_cv_variants.reading(rows(("backend", 50, 5), ("data", 40, 7)))
    assert differs is False
    assert text == (
        "No difference of two times or more between the CVs: data 17.5%, backend 10.0%."
    )
    # exactly two times is one
    differs, text = analytics_cv_variants.reading(rows(("backend", 50, 5), ("data", 40, 8)))
    assert differs is True
    assert text == "data is answered 2.0 times as often as backend: 20.0% against 10.0%."


def test_a_cv_without_enough_applications_is_not_compared():
    differs, text = analytics_cv_variants.reading(rows(("backend", 50, 5), ("data", 24, 12)))
    assert differs is None
    assert text == (
        "Not enough data to compare: fewer than two CVs have 25 applications old enough to count."
    )
    # the third one has enough: the two with enough are compared, the small one is not
    differs, text = analytics_cv_variants.reading(
        rows(("backend", 50, 5), ("data", 24, 12), ("full", 30, 3))
    )
    assert differs is False and "data" not in text


def test_no_answer_at_all_and_one_cv_never_answered():
    differs, text = analytics_cv_variants.reading(rows(("backend", 30, 0), ("data", 30, 0)))
    assert (differs, text) == (False, "No difference between the CVs: none of them was answered.")
    differs, text = analytics_cv_variants.reading(rows(("backend", 30, 0), ("data", 30, 3)))
    assert differs is True
    assert text == "data is answered and backend is not: 10.0% against 0.0%."


def test_nothing_on_record(session):
    apply(session, None, answer="rejection", times=3)
    data = build(session)
    assert (data["sent"], data["recorded"], data["rows"]) == (3, 0, [])
    assert data["unknown"]["applications"] == 3 and data["differs"] is None


def test_the_section_is_live_and_needs_no_period_before():
    section = next(one for one in analytics_reports.SECTIONS if one.key == "cv_variants")
    assert section.live and section.self_contained
    keys = [one.key for one in analytics_reports.SECTIONS]
    assert keys.index("cv_variants") == keys.index("calibration") + 1


def page(client, period: analytics_periods.Period = WEEK) -> str:
    return client.get(f"/analytics?period={period.start.isoformat()}").text


def section(text: str, key: str) -> str:
    return re.search(rf'<section class="panel-card" id="section-{key}">.*?</section>', text, re.S)[
        0
    ]


def test_the_page_draws_the_table_and_the_reading(client, session):
    old = dt.datetime.now(dt.UTC) - dt.timedelta(days=40)
    week = analytics_periods.Period(old.date(), old.date() + dt.timedelta(days=7))
    apply(session, "backend", answer="rejection", sent=old, times=2)
    apply(session, "backend", sent=old, times=23)
    apply(session, "data", answer="interview", sent=old, times=30)
    apply(session, None, sent=old, times=2)
    session.commit()
    found = section(page(client, week), "cv_variants")
    assert re.findall(r'<tr data-cv="([^"]*)"', found) == ["data", "backend", ""]
    backend = re.search(r'<tr data-cv="backend".*?</tr>', found, re.S)[0]
    assert re.findall(r'data-column="(\w+)">([^<]*)<', backend) == [
        ("answered", "8.0%"),
        ("interview", "0.0%"),
    ]
    reading = re.search(r'data-reading="cv-variants">([^<]*)<', found)[1]
    assert reading == "data is answered 12.5 times as often as backend: 100.0% against 8.0%."
    # the row without a record says so and has no share: two applications
    unknown = re.search(r'<tr data-cv="".*?</tr>', found, re.S)[0]
    assert "<td>unknown</td>" in unknown and "%" not in unknown


def test_the_page_says_when_nothing_is_on_record(client, session):
    apply(session, None, times=2)
    session.commit()
    found = section(page(client), "cv_variants")
    assert 'id="cv-variants-none"' in found and "<table" not in found


def test_the_page_says_when_the_recorded_ones_are_too_young(client, session):
    apply(session, "backend", sent=dt.datetime.now(dt.UTC) - dt.timedelta(days=1), times=2)
    session.commit()
    found = section(client.get("/analytics").text, "cv_variants")
    assert 'id="cv-variants-young"' in found and "2 applications have their CV" in found


def applications(session, period: analytics_periods.Period = WEEK) -> dict:
    session.commit()
    return analytics_applications.build(session, period, dt.UTC, NOW)


def test_the_applications_of_a_period_by_the_cv_sent(session):
    apply(session, "backend", answer="rejection")
    apply(session, "backend", times=2)
    apply(session, "data", answer="interview", times=4)
    apply(session, None, answer="rejection", times=2)
    data = applications(session)
    assert data["by_cv"] == [
        {"cv": "data", "sent": 4, "answered": 4, "interview": 4},
        {"cv": "backend", "sent": 3, "answered": 1, "interview": 0},
        {"cv": None, "sent": 2, "answered": 2, "interview": 0},
    ]
    assert sorted({row["cv"] or "" for row in data["rows"]}) == ["", "backend", "data"]


def test_without_a_record_the_applications_are_not_split(client, session):
    apply(session, None, answer="rejection", times=2)
    assert applications(session)["by_cv"] == []
    found = section(page(client), "applications")
    assert 'id="applications-by-cv"' not in found and '<th title="The CV' not in found


def test_the_applications_table_gets_the_cv_column(client, session):
    apply(session, "backend", answer="rejection")
    apply(session, None)
    session.commit()
    found = section(page(client), "applications")
    by_cv = re.search(r'id="applications-by-cv".*?</table>', found, re.S)[0]
    assert re.findall(r'<tr data-cv="([^"]*)"><td>([^<]*)</td>', by_cv) == [
        ("backend", "backend"),
        ("", "unknown"),
    ]
    assert ">CV</th>" in found and '<td class="text-nowrap">backend</td>' in found


def calibration(session) -> dict:
    session.commit()
    return analytics_calibration.build(session, WEEK, dt.UTC, NOW)


def match_bands(data: dict) -> dict[str, int]:
    measure = next(one for one in data["measures"] if one["key"] == "match")
    return {band["key"]: band["applications"] for band in measure["bands"] if band["applications"]}


def test_a_match_counts_with_the_cv_that_went_out(session):
    # read with the CV sent, and later once more with another one: the first counts
    apply(session, "data", analyses=(("data", 85), ("backend", 30)))
    # only ever read with another CV: left out and counted
    apply(session, "data", analyses=(("backend", 90),), times=2)
    # nothing on record: the latest analysis, as before
    apply(session, None, analyses=(("backend", 45), ("data", 65)))
    # not analysed at all: neither in a band nor left out
    apply(session, "data")
    data = calibration(session)
    assert match_bands(data) == {"top": 1, "good": 1}
    assert data["other_cv"] == 2
    verdict = next(one for one in data["measures"] if one["key"] == "verdict")
    assert verdict["covered"] == 2
    # the rule score has nothing to do with the CV
    assert next(one for one in data["measures"] if one["key"] == "score")["covered"] == 5


def test_an_analysis_from_before_the_variants_read_the_default(session, cv_dir):
    (cv_dir / "backend.md").write_text("# Alex Doe\n\nPython and FastAPI.\n")
    (cv_dir / "data.md").write_text("# Alex Doe\n\nAirflow and Spark.\n")
    # the default is the first by name: backend
    apply(session, "backend", analyses=((None, 85),))
    apply(session, "data", analyses=((None, 85),))
    data = calibration(session)
    assert match_bands(data) == {"top": 1}
    assert data["other_cv"] == 1


def test_the_page_says_how_many_matches_were_left_out(client, session):
    old = dt.datetime.now(dt.UTC) - dt.timedelta(days=40)
    week = analytics_periods.Period(old.date(), old.date() + dt.timedelta(days=7))
    apply(session, "data", sent=old, analyses=(("backend", 90),))
    apply(session, "data", sent=old, analyses=(("data", 90),))
    session.commit()
    found = section(page(client, week), "calibration")
    note = re.search(r'id="calibration-other-cv">([^<]*)<', found)[1]
    assert note.startswith("1 application left out of Claude's two tables")
    # nothing left out, no note
    session.execute(models.ClaudeAnalysis.__table__.update().values(cv_variant="data"))
    session.commit()
    assert 'id="calibration-other-cv"' not in section(page(client, week), "calibration")

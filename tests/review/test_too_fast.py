"""Tests for the guard against an accidental second decision: two decisions on different
vacancies less than two seconds apart are asked about first, and the same decision twice
changes nothing (#146, docs/queue.md#too-fast).
"""

import datetime as dt

import pytest
import sqlalchemy as sa

import job_radar.dedup as dedup
import job_radar.models as models
import job_radar.review.undo as review_undo

APPLIED = models.OpportunityState.APPLIED
IGNORE = models.OpportunityState.IGNORE


def vacancy(session, title, company="Acme"):
    o = models.Opportunity(
        title=title,
        company=dedup.get_or_create_company(session, company),
        state=models.OpportunityState.NEW,
    )
    session.add(o)
    session.commit()
    return o


def decided(session, o, state=APPLIED):
    action = review_undo.change_state(session, o, state)
    session.commit()
    return action


def as_utc(value):
    return value if value.tzinfo else value.replace(tzinfo=dt.UTC)


def actions(session):
    return session.scalars(sa.select(models.UserAction)).all()


def test_a_second_decision_on_another_vacancy_too_soon_is_too_fast(session):
    one, two = vacancy(session, "Backend Engineer"), vacancy(session, "Data Engineer", "Globex")
    action = decided(session, one)
    now = as_utc(action.created_at) + dt.timedelta(seconds=0.4)
    with pytest.raises(review_undo.TooFast) as caught:
        review_undo.check_pace(session, two, IGNORE, now=now)
    too_fast = caught.value
    assert too_fast.previous == "applied · Backend Engineer — Acme"
    assert too_fast.asked == "ignore · Data Engineer — Globex"
    assert too_fast.seconds == pytest.approx(0.4)


def test_after_two_seconds_it_is_not_too_fast(session):
    one, two = vacancy(session, "Backend Engineer"), vacancy(session, "Data Engineer")
    action = decided(session, one)
    later = as_utc(action.created_at) + review_undo.TOO_FAST
    review_undo.check_pace(session, two, IGNORE, now=later)


def test_changing_your_mind_on_the_same_vacancy_is_not_asked(session):
    one = vacancy(session, "Backend Engineer")
    action = decided(session, one)
    review_undo.check_pace(session, one, IGNORE, now=as_utc(action.created_at))


def test_an_undone_decision_does_not_count(session):
    one, two = vacancy(session, "Backend Engineer"), vacancy(session, "Data Engineer")
    action = decided(session, one)
    review_undo.undo(session, action.id)
    review_undo.check_pace(session, two, IGNORE, now=as_utc(action.created_at))


def test_the_state_route_asks_before_a_second_decision(client, session):
    one, two = vacancy(session, "Backend Engineer"), vacancy(session, "Data Engineer", "Globex")
    assert client.post(
        f"/opportunities/{one.id}/state", data={"state": "applied", "from": "panel"}
    ).is_success
    response = client.post(
        f"/opportunities/{two.id}/state", data={"state": "ignore", "from": "panel"}
    )
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["previous"] == "applied · Backend Engineer — Acme"
    assert detail["asked"] == "ignore · Data Engineer — Globex"
    session.refresh(two)
    assert two.state is models.OpportunityState.NEW
    # Yes in the dialog sends it again, confirmed.
    response = client.post(
        f"/opportunities/{two.id}/state",
        data={"state": "ignore", "from": "panel", "confirmed": "1"},
    )
    assert response.is_success
    session.refresh(two)
    assert two.state is IGNORE


def test_the_ignore_reason_route_asks_too(client, session):
    one, two = vacancy(session, "Backend Engineer"), vacancy(session, "Data Engineer")
    client.post(f"/opportunities/{one.id}/state", data={"state": "applied", "from": "panel"})
    data = {"action": "ignore", "kind": "salary", "from": "panel"}
    response = client.post(f"/opportunities/{two.id}/notes", data=data)
    assert response.status_code == 409
    assert response.json()["detail"]["asked"] == "ignore (salary) · Data Engineer — Acme"
    session.refresh(two)
    assert two.state is models.OpportunityState.NEW
    assert not session.scalars(sa.select(models.OpportunityNote)).all()
    response = client.post(f"/opportunities/{two.id}/notes", data=data | {"confirmed": "1"})
    assert response.is_success


def test_a_plain_note_is_never_asked_about(client, session):
    one, two = vacancy(session, "Backend Engineer"), vacancy(session, "Data Engineer")
    client.post(f"/opportunities/{one.id}/state", data={"state": "applied", "from": "panel"})
    response = client.post(
        f"/opportunities/{two.id}/notes", data={"action": "note", "comment": "later"}
    )
    assert response.is_success


def test_the_same_decision_twice_is_logged_once(client, session):
    one = vacancy(session, "Backend Engineer")
    for _ in range(2):
        response = client.post(
            f"/opportunities/{one.id}/state", data={"state": "applied", "from": "panel"}
        )
        assert response.is_success
    assert len(actions(session)) == 1


def test_every_page_has_the_too_fast_dialog(client, session):
    vacancy(session, "Backend Engineer")
    html = client.get("/").text
    assert 'id="too-fast-dialog"' in html
    # one decision at a time, the 409 opens the dialog, Yes resends with confirmed=1
    assert "htmx:confirm" in html and "confirmed" in html
    # The answer is matched by its request: after a panel swap htmx reports it on #detail,
    # not on the button, and matching by the button left every later decision dropped (#148).
    guard = html[html.index('id="too-fast-dialog"') :]
    assert "xhr !== sending.xhr" in guard


def test_queue_keys_ignore_auto_repeat(client, session):
    vacancy(session, "Backend Engineer")
    html = client.get("/").text
    keys = html[html.index("Keyboard: J/K move") :]
    assert "event.repeat" in keys[: keys.index('key === "i"')]

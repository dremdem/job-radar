"""Tests for the log of your recent actions and its page (#92, docs/queue.md#log)."""

import datetime as dt

import job_radar.dedup as dedup
import job_radar.models as models
import job_radar.review.log as review_log
import job_radar.review.undo as review_undo
import job_radar.sources.manual as sources_manual


def now() -> dt.datetime:
    """The time when the test runs. Taken at import it would be minutes old on a slow
    run, and the events dated "a minute from now" would sort before the decisions the
    test makes, which are stamped with the real time (#130)."""
    return dt.datetime.now(dt.UTC)


def vacancy(session, title, company="Acme", state=models.OpportunityState.NEW):
    o = models.Opportunity(
        title=title, company=dedup.get_or_create_company(session, company), state=state
    )
    session.add(o)
    session.commit()
    return o


def test_log_lists_every_kind_of_action_newest_first(session):
    first = vacancy(session, "Backend Engineer")
    second = vacancy(session, "Data Engineer", company="Globex")
    review_undo.change_state(session, first, models.OpportunityState.APPLIED)
    session.commit()
    review_undo.ignore_with_reason(session, second, models.NoteKind.STACK, "Java")
    sources_manual.add_event(session, first, "call", now() + dt.timedelta(minutes=1), "recruiter")
    session.add(
        models.Application(
            company=first.company,
            opportunity_id=first.id,
            applied_at=now() + dt.timedelta(minutes=2),
        )
    )
    session.commit()
    entries = review_log.recent(session)
    whats = [e.what for e in entries]
    assert whats[0] == "applied" and entries[0].group == "applications"
    assert whats[1] == "call" and entries[1].group == "notes"
    # the ignore with a reason is one decision, not a decision and a note
    assert "ignore (stack: Java)" in whats[2] and entries[2].group == "decisions"
    assert whats[3] == "applied" and entries[3].group == "decisions"
    assert len(entries) == 4
    assert entries[2].opportunity.id == second.id and entries[2].company == "Globex"
    assert [e.what for e in review_log.recent(session, group="decisions")] == whats[2:]


def test_undone_decisions_stay_in_the_log_marked(session):
    o = vacancy(session, "Backend Engineer")
    action = review_undo.change_state(session, o, models.OpportunityState.IGNORE)
    session.commit()
    review_undo.undo(session, action.id)
    [entry] = review_log.recent(session)
    assert entry.what == "ignore" and entry.undone


def test_decisions_from_before_the_log_come_from_the_vacancy(session):
    # Vacancies moved before decisions were logged (#56) still show their last state.
    o = vacancy(session, "Old role", state=models.OpportunityState.INTERESTED)
    o.state_changed_at = now() - dt.timedelta(days=30)
    vacancy(session, "Untouched role")
    session.commit()
    [entry] = review_log.recent(session)
    assert entry.what == "interested" and entry.opportunity.id == o.id


def test_log_page_links_to_vacancies_and_filters_by_kind(client, session):
    o = vacancy(session, "Backend Engineer")
    client.post(f"/opportunities/{o.id}/state", data={"state": "applied", "from": "panel"})
    sources_manual.add_event(session, o, "call", now() + dt.timedelta(minutes=1), "recruiter")
    session.commit()
    text = client.get("/log").text
    assert f'href="/opportunities/{o.id}"' in text
    assert "Backend Engineer" in text and "Acme" in text
    assert text.index(">call<") < text.index(">applied<")
    assert 'href="/log?kind=decisions"' in text
    text = client.get("/log?kind=decisions").text
    assert ">applied<" in text and ">call<" not in text
    # in the top nav
    assert 'href="/log"' in client.get("/").text


def test_u_opens_the_undo_confirmation(client, session):
    vacancy(session, "Backend Engineer")
    page = client.get("/").text
    assert "U undo" in page
    # U and Z both ask first; the dialog links to the log
    assert '"u"' in page and '"z"' in page
    assert 'id="undo-dialog"' in page and 'href="/log"' in page

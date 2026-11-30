"""Tests for hiding the vacancy list on the queue page: the toggle button, the `[` key
and the remembered choice (docs/queue.md, "Hide the list").
"""

import job_radar.dedup as dedup
import job_radar.models as models


def seed(session):
    session.add(
        models.Opportunity(title="Fresh role", company=dedup.get_or_create_company(session, "Acme"))
    )
    session.commit()


def test_queue_has_the_list_toggle(client, session):
    seed(session)
    text = client.get("/").text
    assert 'id="list-toggle"' in text
    assert 'aria-controls="inbox-list"' in text
    assert 'id="inbox-list"' in text


def test_toggle_key_and_remembered_choice(client, session):
    seed(session)
    text = client.get("/").text
    # The `[` key toggles, and the choice is read before the first paint.
    assert 'key === "["' in text
    assert "jr-list-hidden" in text


def test_empty_queue_has_no_toggle(client):
    assert 'id="list-toggle"' not in client.get("/").text

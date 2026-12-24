"""The CV that went out with an application: marking a vacancy applied records the CV
in effect and its version, undo forgets it, a merge carries it, and the card of an
applied vacancy shows it and takes a correction."""

import datetime as dt
import re

import claude_fakes

import job_radar.dedup as dedup
import job_radar.history.contacts as history_contacts
import job_radar.models as models
import job_radar.profile.variants as profile_variants
import job_radar.review.cv as review_cv
import job_radar.review.undo as review_undo
import job_radar.sources.manual as sources_manual

BACKEND = "# Alex Doe, backend engineer\n\nPython, FastAPI and PostgreSQL for 8 years.\n"
DATA = "# Alex Doe, data engineer\n\nAirflow, Spark and PostgreSQL pipelines.\n"
ROLES = {"backend": ("backend",), "data": ("data_engineer",)}
APPLIED = models.OpportunityState.APPLIED


def two_cvs(session, cv_dir) -> dict[str, str]:
    """Two CVs marked for their roles; the version of each by its name."""
    (cv_dir / "backend.md").write_text(BACKEND)
    (cv_dir / "data.md").write_text(DATA)
    profile_variants.save_marks(session, profile_variants.Marks(roles=ROLES))
    found = profile_variants.found(profile_variants.Paths(None, cv_dir))
    return {variant.name: variant.cv.digest for variant in found}


def sent(session, opportunity) -> tuple[str | None, str | None]:
    session.expire_all()
    stored = session.get(models.Opportunity, opportunity.id)
    return stored.cv_sent, stored.cv_sent_version


def mark(client, opportunity, state: str = "applied", source: str = "page") -> str:
    data = {"state": state, "from": source}
    response = client.post(f"/opportunities/{opportunity.id}/state", data=data)
    assert response.status_code == 200
    return response.text


def box(page: str) -> tuple[str | None, list[tuple[str, bool]], str]:
    """The CV sent as the card draws it: the recorded name, each option with whether it
    is the selected one, and the note beside it."""
    found = re.search(r'<div id="cv-sent".*?</div>', page, re.DOTALL)[0]
    if "<form" not in found:
        return None, [], ""
    options = [
        (value, bool(selected))
        for value, selected in re.findall(r'<option value="([^"]*)"( selected)?>', found)
    ]
    note = re.search(r'id="cv-sent-note">([^<]*)<', found)[1]
    return re.search(r'data-sent="([^"]*)"', found)[1], options, note


def test_applied_records_the_cv_in_effect_and_its_version(client, session, cv_dir):
    versions = two_cvs(session, cv_dir)
    o = claude_fakes.vacancy(session, title="Senior Backend Engineer")
    assert sent(session, o) == (None, None)
    page = mark(client, o)
    assert sent(session, o) == ("backend", versions["backend"])
    # the buttons of the page bring the line of the history with them
    assert '<div id="cv-sent" hx-swap-oob="true">' in page
    name, options, note = box(page)
    assert name == "backend"
    assert options == [("", False), ("backend", True), ("data", False)]
    assert note == f"recorded when you marked it applied, version {versions['backend']}"
    # and the page of the vacancy shows it without the out-of-band mark
    whole = client.get(f"/opportunities/{o.id}").text
    assert box(whole)[0] == "backend" and "hx-swap-oob" not in whole.split('id="cv-sent"')[1][:20]


def test_the_cv_chosen_on_the_card_is_the_one_recorded(client, session, cv_dir):
    versions = two_cvs(session, cv_dir)
    o = claude_fakes.vacancy(session, title="Senior Backend Engineer")
    client.post(f"/opportunities/{o.id}/cv", data={"variant": "data"})
    # from the panel of the queue the whole card is redrawn
    panel = mark(client, o, source="panel")
    assert sent(session, o) == ("data", versions["data"])
    assert box(panel)[0] == "data"


def test_a_vacancy_that_is_not_applied_shows_no_cv_sent(client, session, cv_dir):
    two_cvs(session, cv_dir)
    o = claude_fakes.vacancy(session, title="Senior Backend Engineer")
    assert box(client.get(f"/opportunities/{o.id}").text) == (None, [], "")
    mark(client, o)
    # leaving Applied empties the line again
    assert box(mark(client, o, "interested")) == (None, [], "")


def test_one_cv_is_recorded_and_not_shown(client, session, cv_path):
    cv_path.write_text(BACKEND)
    o = claude_fakes.vacancy(session)
    page = mark(client, o)
    name, version = sent(session, o)
    assert name == "cv" and version
    assert box(page) == (None, [], "")
    assert "CV sent" not in client.get(f"/opportunities/{o.id}").text


def test_without_a_cv_nothing_is_recorded(client, session):
    o = claude_fakes.vacancy(session)
    mark(client, o)
    assert sent(session, o) == (None, None)


def test_undo_forgets_the_cv_sent(client, session, cv_dir):
    two_cvs(session, cv_dir)
    o = claude_fakes.vacancy(session, title="Senior Backend Engineer")
    mark(client, o)
    last = client.get("/undo").json()
    assert client.post("/undo", data={"action": last["action"]}).status_code == 200
    assert sent(session, o) == (None, None)


def test_marking_an_applied_vacancy_again_keeps_the_record(session, cv_dir):
    versions = two_cvs(session, cv_dir)
    o = claude_fakes.vacancy(session, title="Senior Backend Engineer")
    review_undo.change_state(session, o, APPLIED)
    session.commit()
    # the CV of the vacancy changes afterwards: what went out did not
    review_cv.choose(session, o, "data")
    review_undo.change_state(session, o, APPLIED)
    session.commit()
    assert sent(session, o) == ("backend", versions["backend"])
    # undoing a later step leaves it too
    review_undo.change_state(session, o, models.OpportunityState.IGNORE)
    session.commit()
    review_undo.undo(session, review_undo.last_action(session).action.id)
    assert sent(session, o) == ("backend", versions["backend"])


def test_an_applied_event_added_by_hand_records_it(session, cv_dir):
    versions = two_cvs(session, cv_dir)
    today = claude_fakes.vacancy(session, title="Senior Backend Engineer")
    sources_manual.add_event(session, today, "applied", dt.datetime.now(dt.UTC))
    session.commit()
    assert sent(session, today) == ("backend", versions["backend"])
    # sent a month ago: the file may have changed since, so no version is claimed
    old = claude_fakes.vacancy(session, title="Data Engineer")
    month_ago = dt.datetime.now(dt.UTC) - dt.timedelta(days=30)
    sources_manual.add_event(session, old, "applied", month_ago)
    session.commit()
    assert sent(session, old) == ("data", None)
    # another applied event on an applied vacancy changes nothing
    review_cv.choose(session, old, "backend")
    sources_manual.add_event(session, old, "applied", dt.datetime.now(dt.UTC))
    session.commit()
    assert sent(session, old) == ("data", None)


def applied_by_mail(session, title="Senior Backend Engineer") -> models.Opportunity:
    """A vacancy Job Radar marked applied by itself: nobody said which CV went out."""
    o = claude_fakes.vacancy(session, title=title)
    o.state = APPLIED
    o.state_changed_at = dt.datetime.now(dt.UTC)
    session.commit()
    return o


def test_an_application_known_from_mail_is_unknown_and_can_be_corrected(client, session, cv_dir):
    two_cvs(session, cv_dir)
    o = applied_by_mail(session)
    name, options, note = box(client.get(f"/opportunities/{o.id}").text)
    assert name == "" and options[0] == ("", True)
    assert note == "nothing was recorded; pick it if you remember"
    corrected = client.post(f"/opportunities/{o.id}/cv-sent", data={"variant": "data"})
    assert box(corrected.text) == (
        "data",
        [("", False), ("backend", False), ("data", True)],
        "no version recorded",
    )
    assert "hx-swap-oob" not in corrected.text
    assert sent(session, o) == ("data", None)
    # and back to unknown
    cleared = client.post(f"/opportunities/{o.id}/cv-sent", data={"variant": ""})
    assert box(cleared.text)[0] == ""
    assert sent(session, o) == (None, None)


def test_a_correction_to_the_same_cv_keeps_the_version(client, session, cv_dir):
    versions = two_cvs(session, cv_dir)
    o = claude_fakes.vacancy(session, title="Senior Backend Engineer")
    mark(client, o)
    client.post(f"/opportunities/{o.id}/cv-sent", data={"variant": "backend"})
    assert sent(session, o) == ("backend", versions["backend"])


def test_a_correction_takes_a_known_cv_of_an_applied_vacancy_only(client, session, cv_dir):
    two_cvs(session, cv_dir)
    o = claude_fakes.vacancy(session, title="Senior Backend Engineer")
    url = f"/opportunities/{o.id}/cv-sent"
    assert client.post(url, data={"variant": "data"}).status_code == 409
    mark(client, o)
    assert client.post(url, data={"variant": "nope"}).status_code == 422
    assert sent(session, o)[0] == "backend"


def test_a_cv_whose_file_is_gone_stays_on_record(client, session, cv_dir):
    versions = two_cvs(session, cv_dir)
    o = claude_fakes.vacancy(session, title="Senior Backend Engineer")
    mark(client, o)
    (cv_dir / "backend.md").rename(cv_dir / "api.md")
    page = client.get(f"/opportunities/{o.id}").text
    name, options, _ = box(page)
    assert name == "backend"
    assert options == [("", False), ("backend", True), ("api", False), ("data", False)]
    assert "backend (file gone)" in page
    # choosing it again is no change
    client.post(f"/opportunities/{o.id}/cv-sent", data={"variant": "backend"})
    assert sent(session, o) == ("backend", versions["backend"])
    # with one file left the record is still shown: it is not that file
    (cv_dir / "data.md").unlink()
    assert box(client.get(f"/opportunities/{o.id}").text)[0] == "backend"


def test_a_merge_keeps_what_is_known_about_the_cv(session, cv_dir):
    versions = two_cvs(session, cv_dir)
    keep = applied_by_mail(session)
    dup = claude_fakes.vacancy(session, title="Senior Backend Engineer")
    review_cv.choose(session, dup, "data")
    review_undo.change_state(session, dup, APPLIED)
    session.commit()
    dedup.merge_opportunities(session, keep, dup)
    session.commit()
    stored = session.get(models.Opportunity, keep.id)
    assert (stored.cv_variant, stored.cv_sent, stored.cv_sent_version) == (
        "data",
        "data",
        versions["data"],
    )
    # the record of the one that stays wins
    other = claude_fakes.vacancy(session, title="Senior Backend Engineer")
    review_cv.choose(session, other, "backend")
    review_undo.change_state(session, other, APPLIED)
    session.commit()
    dedup.merge_opportunities(session, keep, other)
    session.commit()
    assert sent(session, keep) == ("data", versions["data"])


def test_the_company_history_names_the_cv_of_an_application(client, session, cv_dir):
    two_cvs(session, cv_dir)
    backend = claude_fakes.vacancy(session, title="Senior Backend Engineer")
    sources_manual.add_event(session, backend, "applied", dt.datetime.now(dt.UTC))
    session.commit()
    events = history_contacts.company_history(session, backend.company_id)
    assert [(e.kind, e.cv) for e in events] == [("applied", "backend")]
    page = client.get(f"/opportunities/{backend.id}").text
    history = page.split('id="sec-history"')[1]
    assert "Senior Backend Engineer · CV: backend" in history
    # the other vacancies of the company say theirs
    data = claude_fakes.vacancy(session, title="Data Engineer")
    assert data.company_id == backend.company_id
    others = client.get(f"/opportunities/{data.id}").text.split("Other vacancies here")[1]
    assert "Senior Backend Engineer</a> · CV: backend" in others.split("</ul>")[0]


def test_with_one_cv_the_history_names_none(client, session, cv_path):
    cv_path.write_text(BACKEND)
    o = claude_fakes.vacancy(session)
    sources_manual.add_event(session, o, "applied", dt.datetime.now(dt.UTC))
    session.commit()
    assert "CV: cv" not in client.get(f"/opportunities/{o.id}").text

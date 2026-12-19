"""A desktop notification when Claude answers in the vacancy chat (#89).

The chat section carries whether a question is still waiting for its answer. When a redraw
turns a waiting chat into an answered one, the browser jumps to the end of the chat (like
`C`, #87) and, if the page is in the background, shows a notification whose click does the
same jump. The browser part runs the real page in headless Chromium with htmx blocked: the
test swaps the section itself and fires `htmx:afterSettle`, as htmx would after a poll. It
needs Playwright and its Chromium, which the project does not install:
    uv run --with playwright pytest tests/web/test_chat_notify.py
Without them that test is skipped, and the markup test still runs.
"""

import browser_helpers
import claude_fakes
import pytest

import job_radar.ai.claude.analysis as claude_analysis
import job_radar.ai.claude.runner as claude_runner
import job_radar.models as models


def ask(session, o, answered):
    """Add a question and, when `answered`, Claude's answer to it."""
    analysis = claude_analysis.latest(session, o.id)
    session.add(
        models.ClaudeMessage(
            opportunity_id=o.id,
            analysis_id=analysis.id,
            role="user",
            text="How do I answer the TensorFlow requirement?\n" * 30,
        )
    )
    session.add(
        models.ClaudeMessage(
            opportunity_id=o.id,
            analysis_id=analysis.id,
            role="assistant",
            text="Say you used PyTorch in production." if answered else "",
            state="done" if answered else "running",
        )
    )
    session.commit()


def section(html):
    start = html.index('<section id="claude-section"')
    return html[start : html.index("</section>", start) + len("</section>")]


def test_the_section_says_whether_the_chat_waits(client, session, tmp_path):
    o = claude_fakes.analyzed(session, tmp_path)
    ask(session, o, answered=False)
    waiting = section(client.get(f"/opportunities/{o.id}/claude").text)
    assert 'data-chat-pending="1"' in waiting and f'data-opportunity="{o.id}"' in waiting

    message = session.query(models.ClaudeMessage).filter_by(role="assistant").one()
    message.text, message.state = "Done.", "done"
    session.commit()
    answered = section(client.get(f"/opportunities/{o.id}/claude").text)
    assert 'data-chat-pending="0"' in answered


STUB = """() => {
  window.shown = [];
  window.Notification = function (title, options) {
    this.title = title; this.body = options.body; this.close = () => {};
    window.shown.push(this);
  };
  window.Notification.permission = "granted";
  window.Notification.requestPermission = () => Promise.resolve("granted");
  window.background = false;
  document.hasFocus = () => !window.background;
}"""

SWAP = """html => {
  const old = document.getElementById("claude-section");
  old.outerHTML = html;
  document.body.dispatchEvent(new CustomEvent("htmx:afterSettle", {bubbles: true}));
}"""


def test_an_answer_notifies_and_its_click_goes_to_the_chat(client, session, tmp_path):
    sync_api = pytest.importorskip("playwright.sync_api")
    if not browser_helpers.CHROME.exists():
        pytest.skip(f"no Chromium at {browser_helpers.CHROME}")
    o = claude_fakes.analyzed(session, tmp_path)
    ask(session, o, answered=False)
    page_html = client.get(f"/opportunities/{o.id}").text
    waiting = section(client.get(f"/opportunities/{o.id}/claude").text)
    message = session.query(models.ClaudeMessage).filter_by(role="assistant").one()
    message.text, message.state = "Say you used PyTorch in production.", "done"
    session.commit()
    answered = section(client.get(f"/opportunities/{o.id}/claude").text)

    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch(executable_path=str(browser_helpers.CHROME))
        page = browser.new_page(viewport={"width": 1200, "height": 700})
        # no LinkedIn, no CDN
        page.route("**/*", lambda route, request: route.abort())
        page.set_content(page_html)
        page.evaluate(STUB)
        page.evaluate("window.scrollTo(0, 0)")
        box = "#claude-section textarea[name=text]"

        # Another poll that is still waiting: nothing yet.
        page.evaluate(SWAP, waiting)
        assert page.evaluate("window.shown.length") == 0

        # The answer comes while the page is in the background: one notification.
        page.evaluate("window.background = true")
        page.evaluate(SWAP, answered)
        shown = page.evaluate("window.shown.map(n => [n.title, n.body])")
        assert len(shown) == 1
        title, body = shown[0]
        assert title == "Claude answered"
        assert "Say you used PyTorch" in body and o.title in body
        # the tab says so too, until the window is focused again
        assert page.evaluate("document.title").startswith("✓ ")
        # the next poll of an answered chat does not notify again
        page.evaluate(SWAP, answered)
        assert page.evaluate("window.shown.length") == 1

        # Its click brings the user to the end of the chat, cursor in the box.
        page.evaluate("window.scrollTo(0, 0); document.activeElement.blur()")
        page.evaluate("window.background = false; window.shown[0].onclick()")
        page.wait_for_function("document.activeElement.name === 'text'")
        assert _in_view(page, box)
        assert _in_view(page, ".chat .msg:last-child")
        page.evaluate("window.dispatchEvent(new Event('focus'))")
        assert not page.evaluate("document.title").startswith("✓")
        browser.close()


def test_in_front_an_answer_jumps_without_a_notification(client, session, tmp_path):
    sync_api = pytest.importorskip("playwright.sync_api")
    if not browser_helpers.CHROME.exists():
        pytest.skip(f"no Chromium at {browser_helpers.CHROME}")
    o = claude_fakes.analyzed(session, tmp_path)
    ask(session, o, answered=False)
    page_html = client.get(f"/opportunities/{o.id}").text
    message = session.query(models.ClaudeMessage).filter_by(role="assistant").one()
    message.text, message.state = "Say you used PyTorch in production.", "done"
    session.commit()
    answered = section(client.get(f"/opportunities/{o.id}/claude").text)

    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch(executable_path=str(browser_helpers.CHROME))
        page = browser.new_page(viewport={"width": 1200, "height": 700})
        page.route("**/*", lambda route, request: route.abort())
        page.set_content(page_html)
        page.evaluate(STUB)
        page.evaluate("window.scrollTo(0, 0)")
        page.evaluate(SWAP, answered)
        page.wait_for_function("document.activeElement.name === 'text'")
        assert _in_view(page, "#claude-section textarea[name=text]")
        assert page.evaluate("window.shown.length") == 0
        browser.close()


def test_an_already_answered_chat_or_another_vacancy_does_not_notify(client, session, tmp_path):
    sync_api = pytest.importorskip("playwright.sync_api")
    if not browser_helpers.CHROME.exists():
        pytest.skip(f"no Chromium at {browser_helpers.CHROME}")
    o = claude_fakes.analyzed(session, tmp_path)
    ask(session, o, answered=True)
    page_html = client.get(f"/opportunities/{o.id}").text
    answered = section(client.get(f"/opportunities/{o.id}/claude").text)
    other = claude_fakes.vacancy(session, title="Staff Data Engineer")
    other_answered = section(client.get(f"/opportunities/{other.id}/claude").text)

    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch(executable_path=str(browser_helpers.CHROME))
        page = browser.new_page()
        page.route("**/*", lambda route, request: route.abort())
        page.set_content(page_html)
        page.evaluate(STUB)
        page.evaluate("window.background = true")
        page.evaluate(SWAP, answered)
        page.evaluate(SWAP, other_answered)
        assert page.evaluate("window.shown.length") == 0
        browser.close()


def test_a_finished_analysis_does_not_notify(client, session, tmp_path):
    # #217: analyses run in the background, their rows update by themselves.
    sync_api = pytest.importorskip("playwright.sync_api")
    if not browser_helpers.CHROME.exists():
        pytest.skip(f"no Chromium at {browser_helpers.CHROME}")
    o = claude_fakes.vacancy(session)
    claude_analysis.enqueue(session, [o.id])
    session.commit()
    page_html = client.get(f"/opportunities/{o.id}").text
    assert 'hx-trigger="every 3s"' in section(page_html)
    reply = claude_runner.Reply("{}", dict(claude_fakes.RESULT), "sess-1", None)
    claude_fakes.worker(session, claude_fakes.FakeRunner([reply]), tmp_path).run_once()
    session.expire_all()
    done = section(client.get(f"/opportunities/{o.id}/claude").text)
    assert 'hx-trigger="every 3s"' not in done

    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch(executable_path=str(browser_helpers.CHROME))
        page = browser.new_page()
        page.route("**/*", lambda route, request: route.abort())
        page.set_content(page_html)
        page.evaluate(STUB)
        page.evaluate("window.background = true")
        page.evaluate(SWAP, done)
        assert page.evaluate("window.shown.length") == 0
        assert not page.evaluate("document.title").startswith("✓")
        browser.close()


def _in_view(page, selector):
    return page.evaluate(
        """s => { const r = document.querySelector(s).getBoundingClientRect();
          return r.top >= 0 && r.bottom <= window.innerHeight; }""",
        selector,
    )

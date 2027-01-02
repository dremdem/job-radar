"""The message box of the Claude chat keeps its text, cursor and focus when the chat or
the whole panel is redrawn (#157, docs/dictation.md#the-box-keeps-its-text).

While an answer is pending the chat section is drawn again every 3 s, and each time the
server sends an empty box. These tests run the real page in headless Chromium with htmx
blocked and redraw the section themselves, firing the events htmx fires
(browser_helpers.SWAP). They need Playwright and its Chromium, which the project does not
install:
    uv run --with playwright pytest tests/web/test_chat_draft.py
Without them the tests are skipped.
"""

import collections.abc as cabc
import typing as t

import browser_helpers
import claude_fakes
import pytest

BOX = "#claude-section textarea[name=text]"
QUESTION = "How do I answer the TensorFlow requirement?"


@pytest.fixture
def browser() -> cabc.Iterator[t.Any]:
    sync_api = pytest.importorskip("playwright.sync_api")
    if not browser_helpers.CHROME.exists():
        pytest.skip(f"no Chromium at {browser_helpers.CHROME}")
    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch(executable_path=str(browser_helpers.CHROME))
        yield browser
        browser.close()


def open_page(browser, html, **options):
    page = browser.new_page(**options)
    # no LinkedIn, no CDN
    page.route("**/*", lambda route, request: route.abort())
    page.set_content(html)
    return page


def redraw(page, html, request=None):
    """The chat section comes again from the server, as after a poll."""
    return page.evaluate(browser_helpers.SWAP, ["#claude-section", html, "outerHTML", request])


def cursor(page):
    return page.evaluate(
        "s => { const b = document.querySelector(s); return [b.selectionStart, b.selectionEnd]; }",
        BOX,
    )


def test_the_box_keeps_its_text_when_the_chat_is_redrawn(client, session, tmp_path, browser):
    o = claude_fakes.analyzed(session, tmp_path)
    page = open_page(browser, client.get(f"/opportunities/{o.id}").text)
    fresh = browser_helpers.claude_section(client.get(f"/opportunities/{o.id}/claude").text)
    page.locator(BOX).click()
    page.keyboard.type(QUESTION)
    # the server's section has an empty box
    assert "TensorFlow requirement?" not in fresh
    redraw(page, fresh)
    assert page.locator(BOX).input_value() == QUESTION
    # and again, poll after poll
    redraw(page, fresh)
    redraw(page, fresh)
    assert page.locator(BOX).input_value() == QUESTION


def test_the_cursor_and_the_focus_stay_where_they_were(client, session, tmp_path, browser):
    o = claude_fakes.analyzed(session, tmp_path)
    page = open_page(browser, client.get(f"/opportunities/{o.id}").text)
    fresh = browser_helpers.claude_section(client.get(f"/opportunities/{o.id}/claude").text)
    page.locator(BOX).click()
    page.keyboard.type("Hello world")
    page.evaluate("s => document.querySelector(s).setSelectionRange(5, 5)", BOX)
    # The focus is back before htmx settles: no key can land outside the box, where a
    # letter is a key of the queue.
    assert redraw(page, fresh) == "text"
    assert cursor(page) == [5, 5]
    page.keyboard.type(",")
    assert page.locator(BOX).input_value() == "Hello, world"
    # a selection is kept too: typing replaces it
    page.evaluate("s => document.querySelector(s).setSelectionRange(0, 5)", BOX)
    assert redraw(page, fresh) == "text"
    assert cursor(page) == [0, 5]
    page.keyboard.type("Goodbye")
    assert page.locator(BOX).input_value() == "Goodbye, world"


def test_a_box_without_the_focus_does_not_take_it(client, session, tmp_path, browser):
    o = claude_fakes.analyzed(session, tmp_path)
    page = open_page(browser, client.get(f"/opportunities/{o.id}").text)
    fresh = browser_helpers.claude_section(client.get(f"/opportunities/{o.id}/claude").text)
    page.locator(BOX).fill(QUESTION)
    page.evaluate("document.activeElement.blur()")
    assert redraw(page, fresh) is None
    assert page.evaluate("document.activeElement === document.body")
    assert page.locator(BOX).input_value() == QUESTION


def test_a_sent_message_leaves_the_box_empty(client, session, tmp_path, browser):
    o = claude_fakes.analyzed(session, tmp_path)
    page = open_page(browser, client.get(f"/opportunities/{o.id}").text)
    fresh = browser_helpers.claude_section(client.get(f"/opportunities/{o.id}/claude").text)
    page.locator(BOX).click()
    page.keyboard.type(QUESTION)
    # the answer to the sent message is the section with the message in the chat
    redraw(page, fresh, {"verb": "post", "path": f"/opportunities/{o.id}/chat"})
    assert page.locator(BOX).input_value() == ""
    # the cursor stays in the box for the next question (#188)
    assert page.evaluate("document.activeElement.name") == "text"
    # and the sent text does not come back with the next poll
    redraw(page, fresh)
    assert page.locator(BOX).input_value() == ""


REFUSED = """path => {
  const target = document.getElementById("claude-section");
  const detail = {target, shouldSwap: false, isError: true, requestConfig: {verb: "post", path}};
  target.dispatchEvent(new CustomEvent("htmx:beforeSwap", {bubbles: true, detail}));
}"""


def test_a_message_that_was_not_sent_stays_in_the_box(client, session, tmp_path, browser):
    o = claude_fakes.analyzed(session, tmp_path)
    page = open_page(browser, client.get(f"/opportunities/{o.id}").text)
    fresh = browser_helpers.claude_section(client.get(f"/opportunities/{o.id}/claude").text)
    page.locator(BOX).click()
    page.keyboard.type(QUESTION)
    # the server answered with an error: htmx swaps nothing
    page.evaluate(REFUSED, f"/opportunities/{o.id}/chat")
    redraw(page, fresh)
    assert page.locator(BOX).input_value() == QUESTION


def test_a_message_on_its_way_does_not_come_back(client, session, tmp_path, browser):
    first = claude_fakes.analyzed(session, tmp_path)
    second = claude_fakes.vacancy(session, title="Staff Data Engineer")
    page = open_page(browser, client.get("/").text, viewport={"width": 1300, "height": 800})

    def show(o):
        panel = client.get(f"/opportunities/{o.id}/panel?tab=review").text
        page.evaluate(browser_helpers.SWAP, ["#detail", panel, "innerHTML", None])

    show(first)
    page.locator(BOX).click()
    page.keyboard.type(QUESTION)
    # Ask Claude was pressed: htmx marks the form while the request is on its way
    page.evaluate("document.getElementById('chat-box').classList.add('htmx-request')")
    # the panel moves on before the answer; it comes for a chat that is not on the screen
    show(second)
    show(first)
    assert page.locator(BOX).input_value() == ""


def test_a_quick_prompt_survives_a_redraw(client, session, tmp_path, browser):
    o = claude_fakes.analyzed(session, tmp_path)
    page = open_page(browser, client.get(f"/opportunities/{o.id}").text)
    fresh = browser_helpers.claude_section(client.get(f"/opportunities/{o.id}/claude").text)
    # the button writes into the box without a key being pressed
    page.locator(".quick-prompt").first.click()
    prompt = page.locator(BOX).input_value()
    assert prompt
    assert redraw(page, fresh) == "text"
    assert page.locator(BOX).input_value() == prompt


def test_text_deleted_by_hand_does_not_come_back(client, session, tmp_path, browser):
    o = claude_fakes.analyzed(session, tmp_path)
    page = open_page(browser, client.get(f"/opportunities/{o.id}").text)
    fresh = browser_helpers.claude_section(client.get(f"/opportunities/{o.id}/claude").text)
    page.locator(BOX).click()
    page.keyboard.type(QUESTION)
    redraw(page, fresh)
    page.keyboard.press("Control+a")
    page.keyboard.press("Delete")
    assert page.locator(BOX).input_value() == ""
    redraw(page, fresh)
    assert page.locator(BOX).input_value() == ""


def test_the_text_waits_for_its_vacancy_in_the_panel(client, session, tmp_path, browser):
    first = claude_fakes.analyzed(session, tmp_path)
    second = claude_fakes.vacancy(session, title="Staff Data Engineer")
    page = open_page(browser, client.get("/").text, viewport={"width": 1300, "height": 800})

    def show(o):
        """The panel is drawn again with this vacancy, as the queue does it."""
        panel = client.get(f"/opportunities/{o.id}/panel?tab=review").text
        return page.evaluate(browser_helpers.SWAP, ["#detail", panel, "innerHTML", None])

    show(first)
    page.locator(BOX).click()
    page.keyboard.type("for the first one")
    # the whole panel is redrawn: an analysis finished, a note was added
    assert show(first) == "text"
    assert page.locator(BOX).input_value() == "for the first one"
    # another vacancy has its own box, empty, and the focus does not follow there
    assert show(second) is None
    assert page.locator(BOX).input_value() == ""
    page.locator(BOX).click()
    page.keyboard.type("for the second one")
    # back and forth: each vacancy gets its own text back
    show(first)
    assert page.locator(BOX).input_value() == "for the first one"
    show(second)
    assert page.locator(BOX).input_value() == "for the second one"

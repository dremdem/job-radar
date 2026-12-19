"""The section bookmarks of the vacancy card and its keys: O, C, D, H (#87).

The card (queue panel and vacancy page) has a bar of bookmarks; "Write to Claude" and `C`
jump to the end of the chat and put the cursor in the box. The keys are handled in the
browser, so the second test runs the real page in headless Chromium. It needs Playwright
and its Chromium, which the project does not install:
    uv run --with playwright pytest tests/web/test_card_nav.py
Without them that test is skipped, and the markup tests still run.
"""

import browser_helpers
import claude_fakes
import pytest

import job_radar.ai.claude.analysis as claude_analysis
import job_radar.dedup as dedup
import job_radar.models as models

POSTING = "https://www.linkedin.com/jobs/view/42/"


def with_posting(session, o):
    dedup.upsert_source_record(
        session,
        source_type=models.SourceType.LINKEDIN_ALERT,
        external_id="42",
        url=POSTING,
        opportunity=o,
    )
    session.commit()
    return o


def with_chat(session, o, count=12):
    analysis = claude_analysis.latest(session, o.id)
    for n in range(count):
        session.add(
            models.ClaudeMessage(
                opportunity_id=o.id,
                analysis_id=analysis.id,
                role="user" if n % 2 == 0 else "assistant",
                text=f"message {n}\n" * 8,
            )
        )
    session.commit()
    return o


def test_card_has_section_bookmarks(client, session, tmp_path):
    o = with_posting(session, claude_fakes.analyzed(session, tmp_path))
    for html in (
        client.get(f"/opportunities/{o.id}").text,
        client.get(f"/opportunities/{o.id}/panel").text,
    ):
        nav = html[html.index('class="detail-nav"') :]
        nav = nav[: nav.index("</nav>")]
        for target in ("sec-claude", "sec-description", "sec-history", "chat-box"):
            assert f'href="#{target}"' in nav
            assert f'id="{target}"' in html
        assert "Write to Claude" in nav and "<kbd>C</kbd>" in nav
        # The chat is a block of its own, apart from the analysis.
        assert "chat-block" in html
    page = client.get(f"/opportunities/{o.id}").text
    # O works on the vacancy page too, not only in the queue panel.
    assert "<kbd>O</kbd>" in page and 'data-open-key="o"' in page


def test_keys_jump_to_the_chat_box_and_open_the_posting(client, session, tmp_path):
    sync_api = pytest.importorskip("playwright.sync_api")
    if not browser_helpers.CHROME.exists():
        pytest.skip(f"no Chromium at {browser_helpers.CHROME}")
    o = with_chat(session, with_posting(session, claude_fakes.analyzed(session, tmp_path)))
    html = client.get(f"/opportunities/{o.id}").text

    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch(executable_path=str(browser_helpers.CHROME))
        page = browser.new_page(viewport={"width": 1200, "height": 700})
        # no LinkedIn, no CDN
        page.route("**/*", lambda route, request: route.abort())
        page.set_content(html)
        page.evaluate(
            "() => { window.opened = []; window.open = (url) => { window.opened.push(url); }; }"
        )
        box = page.locator("#claude-section textarea[name=text]")
        assert page.evaluate("window.scrollY") == 0
        assert not box.is_visible() or not _in_view(page, "#claude-section textarea[name=text]")

        page.keyboard.press("c")
        page.wait_for_function("document.activeElement.name === 'text'")
        assert _in_view(page, "#claude-section textarea[name=text]")
        # the last message is right above the box
        assert _in_view(page, ".chat .msg:last-child")
        # typing goes into the box, not to the keys
        page.keyboard.type("dho")
        assert box.input_value() == "dho"
        assert page.evaluate("window.opened") == []

        box.press("Escape")
        page.keyboard.press("h")
        assert _in_view(page, "#sec-history")
        page.keyboard.press("d")
        assert _in_view(page, "#sec-description")

        page.keyboard.press("o")
        assert page.evaluate("window.opened") == [POSTING]

        # The bar's link does the same as C.
        page.evaluate("window.scrollTo(0, 0)")
        box.evaluate("b => b.blur()")
        page.click('.detail-nav a[href="#chat-box"]')
        page.wait_for_function("document.activeElement.name === 'text'")
        assert _in_view(page, "#claude-section textarea[name=text]")
        browser.close()


def _in_view(page, selector):
    return page.evaluate(
        """s => { const r = document.querySelector(s).getBoundingClientRect();
          return r.top >= 0 && r.bottom <= window.innerHeight; }""",
        selector,
    )

"""The Dictate button of the Claude chat in a browser (#157, docs/dictation.md): press,
speak, press again, and the text is in the message box.

The tests run the real page in headless Chromium with a stand-in microphone, recorder and
server answer (STUB), so they check everything the page does around a recording: where the
text lands, what a redraw, a failure or a stray key does to it. The recording itself and
its recognition are the browser's and the service's. htmx is blocked, as in the other
browser tests; a redraw is browser_helpers.SWAP. They need Playwright and its Chromium,
which the project does not install:
    uv run --with playwright pytest tests/web/test_chat_dictation.py
Without them the tests are skipped; the API and the markup are in test_web_dictation.py.
"""

import collections.abc as cabc
import typing as t

import browser_helpers
import claude_fakes
import dictation_fakes
import fastapi.testclient as fastapi_testclient
import pytest

BOX = "#claude-section textarea[name=text]"
IDLE = "🎤 Dictate"

# A microphone that opens at once (or is refused, or keeps the page waiting), a recorder
# that gives 12 bytes when stopped (nothing with mic.empty; mic.broken: it does not start;
# mic.slow: it gives them when the test calls mic.finish), and a server whose answers the
# test queues up: {status, body}, "hold" (answered later through window.pending), "half"
# (the answer began and its body does not come) or "offline". window.aborted counts the
# requests the page gave up.
STUB = """() => {
  window.mic = {asked: 0, open: 0, refuse: null, wait: false, grant: null, empty: false,
                broken: false, slow: false, finish: null};
  window.recorders = [];
  window.posts = [];
  window.answers = [];
  window.pending = [];
  window.aborted = 0;
  const stream = () => {
    let live = true;
    window.mic.open++;
    return {getTracks: () => [{stop: () => { if (live) { live = false; window.mic.open--; } }}]};
  };
  Object.defineProperty(navigator, "mediaDevices", {configurable: true, value: {
    getUserMedia: () => {
      window.mic.asked++;
      if (window.mic.refuse)
        return Promise.reject(new DOMException("Permission denied", window.mic.refuse));
      if (window.mic.wait)
        return new Promise(resolve => { window.mic.grant = () => resolve(stream()); });
      return Promise.resolve(stream());
    }}});
  window.MediaRecorder = class extends EventTarget {
    constructor(stream, options) {
      super();
      this.state = "inactive";
      this.mimeType = (options && options.mimeType) || "audio/webm";
      window.recorders.push(this);
    }
    static isTypeSupported(type) { return type === "audio/webm;codecs=opus"; }
    start() {
      if (window.mic.broken) throw new DOMException("no encoder", "NotSupportedError");
      this.state = "recording";
    }
    stop() {
      if (this.state === "inactive") return;
      this.state = "inactive";
      const finish = () => {
        const data = new Event("dataavailable");
        data.data = new Blob(window.mic.empty ? [] : ["spoken words"], {type: this.mimeType});
        this.dispatchEvent(data);
        this.dispatchEvent(new Event("stop"));
      };
      if (window.mic.slow) window.mic.finish = finish; else setTimeout(finish, 0);
    }
  };
  window.fetch = (url, options) => {
    window.posts.push({url: String(url), method: options.method,
                       type: options.headers["Content-Type"], size: options.body.size});
    const answer = window.answers.length ? window.answers.shift() : {status: 200, body: {text: ""}};
    const response = a => new Response(JSON.stringify(a.body), {status: a.status});
    // a request the page gives up fails as the browser's own does
    const given_up = new Promise((resolve, reject) => {
      options.signal.addEventListener("abort", () => {
        window.aborted++;
        reject(new DOMException("The user aborted a request.", "AbortError"));
      });
    });
    if (answer === "offline") return Promise.reject(new TypeError("Failed to fetch"));
    if (answer === "hold")
      return Promise.race([given_up, new Promise(resolve => {
        window.pending.push(a => resolve(response(a)));
      })]);
    if (answer === "half") return Promise.resolve({ok: true, status: 200, json: () => given_up});
    return Promise.resolve(response(answer));
  };
  // what the page would have sent to Claude
  window.sent = [];
  document.addEventListener("submit", e => {
    e.preventDefault();
    window.sent.push(e.target.id);
  }, true);
  // keys that reach the handlers of the queue and of the card
  window.leaked = [];
  document.addEventListener("keydown", e => window.leaked.push(e.key));
}"""


@pytest.fixture
def client(engine, database_url, tmp_path) -> cabc.Iterator[fastapi_testclient.TestClient]:
    """The web app with a dictation service in place, so the button is drawn."""
    transcriber = dictation_fakes.FakeTranscriber()
    with dictation_fakes.client(database_url, tmp_path, transcriber) as client:
        yield client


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
    page.evaluate(STUB)
    return page


def vacancy_page(browser, client, session, tmp_path, **options):
    o = claude_fakes.analyzed(session, tmp_path)
    return open_page(browser, client.get(f"/opportunities/{o.id}").text, **options), o


def part(page, name):
    return page.locator(f'[data-dictate="{name}"]')


def label(page):
    return part(page, "label").inner_text()


def note(page):
    return part(page, "note").inner_text()


def wait_recording(page):
    page.wait_for_function(
        "window.recorders.length"
        " && window.recorders[window.recorders.length - 1].state === 'recording'"
    )


def wait_label(page, text):
    page.wait_for_function(
        "t => document.querySelector('[data-dictate=label]').textContent.trim() === t", arg=text
    )


def wait_box(page, text):
    page.wait_for_function("([s, t]) => document.querySelector(s).value === t", arg=[BOX, text])


def answer(page, status, body):
    page.evaluate("a => window.answers.push(a)", {"status": status, "body": body})


def says(page, text):
    answer(page, 200, {"text": text})


def test_dictate_puts_the_text_at_the_cursor_and_sends_nothing(client, session, tmp_path, browser):
    page, _ = vacancy_page(browser, client, session, tmp_path)
    page.locator(BOX).fill("Hello world")
    page.evaluate("s => document.querySelector(s).setSelectionRange(5, 5)", BOX)
    page.evaluate("window.answers.push('hold')")
    assert label(page) == IDLE
    assert not part(page, "cancel").is_visible()

    part(page, "main").click()
    wait_recording(page)
    assert label(page).startswith("■ Stop")
    assert part(page, "cancel").is_visible()
    assert page.evaluate("[window.mic.asked, window.mic.open]") == [1, 1]
    # Chrome's own recording format is asked for
    assert page.evaluate("window.recorders[0].mimeType") == "audio/webm;codecs=opus"

    part(page, "main").click()
    page.wait_for_function("window.posts.length === 1")
    assert label(page) == "Transcribing…" and part(page, "main").is_disabled()
    # the microphone is released at Stop, not when the text comes
    assert page.evaluate("window.mic.open") == 0
    assert page.evaluate("window.posts[0]") == {
        "url": "/api/dictation",
        "method": "POST",
        "type": "audio/webm;codecs=opus",
        "size": 12,
    }

    page.evaluate("window.pending.shift()({status: 200, body: {text: ' dear '}})")
    wait_box(page, "Hello dear world")
    # the cursor is in the box, right after the text
    assert page.evaluate("document.activeElement.name") == "text"
    assert page.evaluate("s => document.querySelector(s).selectionStart", BOX) == len("Hello dear")
    assert label(page) == IDLE and part(page, "main").is_enabled()
    assert note(page) == ""
    # nothing went to Claude: sending stays the user's own press
    assert page.evaluate("window.sent") == []
    assert page.evaluate("[window.posts.length, window.recorders.length]") == [1, 1]


@pytest.mark.parametrize(
    ("before", "cursor", "spoken", "after"),
    [
        ("", (0, 0), "Первый вопрос.", "Первый вопрос."),
        ("Первый вопрос.", (14, 14), "Второй вопрос.", "Первый вопрос. Второй вопрос."),
        ("Ask about \nthe salary", (10, 10), "remote and", "Ask about remote and\nthe salary"),
        ("the salary", (0, 0), "Ask about", "Ask about the salary"),
        ("Is it remote, really?", (6, 12), "hybrid", "Is it hybrid, really?"),
        ("Salary (", (8, 8), "in euro", "Salary (in euro"),
        ("see (this)", (5, 9), "that", "see (that)"),
    ],
)
def test_words_do_not_stick_together(
    client, session, tmp_path, browser, before, cursor, spoken, after
):
    page, _ = vacancy_page(browser, client, session, tmp_path)
    page.locator(BOX).fill(before)
    page.evaluate(
        "([s, a, b]) => document.querySelector(s).setSelectionRange(a, b)", [BOX, *cursor]
    )
    says(page, spoken)
    part(page, "main").click()
    wait_recording(page)
    part(page, "main").click()
    wait_box(page, after)


def test_a_box_that_was_not_touched_gets_the_text_at_the_end(client, session, tmp_path, browser):
    page, _ = vacancy_page(browser, client, session, tmp_path)
    # a quick prompt writes into the box and leaves the cursor at its end
    page.locator(".quick-prompt").first.click()
    prompt = page.locator(BOX).input_value()
    says(page, "Добавь про удалённую работу.")
    part(page, "main").click()
    wait_recording(page)
    part(page, "main").click()
    wait_box(page, prompt + " Добавь про удалённую работу.")


def test_cancel_drops_the_recording(client, session, tmp_path, browser):
    page, _ = vacancy_page(browser, client, session, tmp_path)
    page.locator(BOX).fill("as it was")
    part(page, "main").click()
    wait_recording(page)
    part(page, "cancel").click()
    wait_label(page, IDLE)
    assert page.evaluate("[window.mic.open, window.recorders[0].state]") == [0, "inactive"]
    # the recorder's last data arrives after the cancel and goes nowhere
    page.wait_for_timeout(100)
    assert page.evaluate("window.posts") == []
    assert page.locator(BOX).input_value() == "as it was"
    assert not part(page, "cancel").is_visible()


def test_cancel_while_the_browser_still_asks_for_the_microphone(client, session, tmp_path, browser):
    page, _ = vacancy_page(browser, client, session, tmp_path)
    page.evaluate("window.mic.wait = true")
    part(page, "main").click()
    page.wait_for_function("window.mic.asked === 1")
    assert part(page, "main").is_disabled() and part(page, "cancel").is_visible()
    assert "microphone" in note(page)
    part(page, "cancel").click()
    wait_label(page, IDLE)
    assert part(page, "main").is_enabled() and note(page) == ""
    # the permission comes after all: the microphone is closed at once, nothing records
    page.evaluate("window.mic.grant()")
    page.wait_for_function("window.mic.open === 0")
    assert page.evaluate("window.recorders.length") == 0


def test_a_redraw_of_the_chat_does_not_interrupt_a_recording(client, session, tmp_path, browser):
    page, o = vacancy_page(browser, client, session, tmp_path)
    fresh = browser_helpers.claude_section(client.get(f"/opportunities/{o.id}/claude").text)
    page.locator(BOX).fill("Before.")
    says(page, "After.")
    part(page, "main").click()
    wait_recording(page)
    # the poll of a pending answer brings the section as the server draws it: idle
    assert IDLE in fresh
    page.evaluate(browser_helpers.SWAP, ["#claude-section", fresh, "outerHTML", None])
    assert label(page).startswith("■ Stop") and part(page, "cancel").is_visible()
    state = "[window.recorders.length, window.recorders[0].state, window.mic.open]"
    assert page.evaluate(state) == [1, "recording", 1]
    # the focus is on the new Stop button, as it was on the old one
    assert page.evaluate("document.activeElement.dataset.dictate") == "main"
    part(page, "main").click()
    page.evaluate(browser_helpers.SWAP, ["#claude-section", fresh, "outerHTML", None])
    wait_box(page, "Before. After.")
    assert label(page) == IDLE


def test_a_failure_keeps_the_recording_for_another_try(client, session, tmp_path, browser):
    page, o = vacancy_page(browser, client, session, tmp_path)
    fresh = browser_helpers.claude_section(client.get(f"/opportunities/{o.id}/claude").text)
    answer(page, 503, {"detail": "The dictation service is not running."})
    part(page, "main").click()
    wait_recording(page)
    part(page, "main").click()
    page.wait_for_function("document.querySelector('[data-dictate=retry]').hidden === false")
    assert "The dictation service is not running." in note(page)
    assert part(page, "discard").is_visible() and not part(page, "main").is_visible()
    assert page.locator(BOX).input_value() == ""
    # a redraw does not lose the recording that waits
    page.evaluate(browser_helpers.SWAP, ["#claude-section", fresh, "outerHTML", None])
    assert part(page, "retry").is_visible() and "not running" in note(page)

    # the service is back: the same recording goes again
    says(page, "Вторая попытка.")
    part(page, "retry").click()
    wait_box(page, "Вторая попытка.")
    assert page.evaluate("window.posts.map(p => p.size)") == [12, 12]
    assert page.evaluate("window.recorders.length") == 1
    assert label(page) == IDLE and note(page) == ""
    assert not part(page, "retry").is_visible() and not part(page, "discard").is_visible()


def test_a_server_that_does_not_answer_keeps_the_recording_too(client, session, tmp_path, browser):
    page, _ = vacancy_page(browser, client, session, tmp_path)
    page.evaluate("window.answers.push('offline')")
    part(page, "main").click()
    wait_recording(page)
    part(page, "main").click()
    page.wait_for_function("document.querySelector('[data-dictate=retry]').hidden === false")
    assert "did not answer" in note(page)
    # Discard gives it up
    part(page, "discard").click()
    wait_label(page, IDLE)
    assert part(page, "main").is_visible() and note(page) == ""
    assert page.evaluate("window.posts.length") == 1


@pytest.mark.parametrize("answer", ["hold", "half"])
def test_cancel_while_the_text_is_awaited_keeps_the_recording(
    client, session, tmp_path, browser, answer
):
    page, _ = vacancy_page(browser, client, session, tmp_path)
    page.locator(BOX).fill("as it was")
    # the network went after Stop: the answer does not come, or began and does not end
    page.evaluate("a => window.answers.push(a)", answer)
    part(page, "main").click()
    wait_recording(page)
    part(page, "main").click()
    page.wait_for_function("window.posts.length === 1")
    assert label(page) == "Transcribing…" and part(page, "cancel").is_visible()
    part(page, "cancel").click()
    page.wait_for_function("document.querySelector('[data-dictate=retry]').hidden === false")
    # the wait is over, and so is the request; what was said is not lost
    assert "Stopped before the text came" in note(page) and "kept" in note(page)
    assert page.evaluate("window.aborted") == 1
    assert part(page, "discard").is_visible() and not part(page, "cancel").is_visible()
    assert page.locator(BOX).input_value() == "as it was"
    says(page, "Теперь дошло.")
    part(page, "retry").click()
    wait_box(page, "as it was Теперь дошло.")
    assert page.evaluate("window.posts.map(p => p.size)") == [12, 12]
    assert page.evaluate("window.recorders.length") == 1
    assert label(page) == IDLE and note(page) == ""


def test_cancel_before_the_recording_is_whole_keeps_it_too(client, session, tmp_path, browser):
    page, _ = vacancy_page(browser, client, session, tmp_path)
    # a recorder that takes its time to hand over what it recorded
    page.evaluate("window.mic.slow = true")
    part(page, "main").click()
    wait_recording(page)
    part(page, "main").click()
    wait_label(page, "Transcribing…")
    part(page, "cancel").click()
    assert label(page) == "Transcribing…"
    page.evaluate("window.mic.finish()")
    page.wait_for_function("document.querySelector('[data-dictate=retry]').hidden === false")
    assert "kept" in note(page)
    # nothing went to the server, and the microphone is closed
    assert page.evaluate("[window.posts.length, window.mic.open]") == [0, 0]
    says(page, "Сказано один раз.")
    part(page, "retry").click()
    wait_box(page, "Сказано один раз.")
    assert page.evaluate("window.posts.map(p => p.size)") == [12]
    assert label(page) == IDLE and note(page) == ""


def test_nothing_heard_leaves_the_box_alone(client, session, tmp_path, browser):
    page, _ = vacancy_page(browser, client, session, tmp_path)
    page.locator(BOX).fill("as it was")
    says(page, "  ")
    part(page, "main").click()
    wait_recording(page)
    part(page, "main").click()
    page.wait_for_function("document.querySelector('[data-dictate=note]').textContent !== ''")
    assert "Nothing was heard" in note(page)
    assert page.locator(BOX).input_value() == "as it was"
    assert label(page) == IDLE and part(page, "main").is_enabled()


@pytest.mark.parametrize(
    ("error", "advice"), [("NotAllowedError", "site settings"), ("NotFoundError", "found none")]
)
def test_a_refused_microphone_says_so(client, session, tmp_path, browser, error, advice):
    page, _ = vacancy_page(browser, client, session, tmp_path)
    page.evaluate("name => { window.mic.refuse = name; }", error)
    part(page, "main").click()
    page.wait_for_function("document.querySelector('[data-dictate=note]').textContent !== ''")
    assert "The microphone is not available" in note(page) and advice in note(page)
    assert label(page) == IDLE and part(page, "main").is_enabled()
    assert page.evaluate("[window.recorders.length, window.posts.length]") == [0, 0]
    # allowed meanwhile: the next press records
    page.evaluate("window.mic.refuse = null")
    part(page, "main").click()
    wait_recording(page)
    assert note(page) == ""


def test_a_page_that_gets_no_microphone_says_so(client, session, tmp_path, browser):
    page, _ = vacancy_page(browser, client, session, tmp_path)
    # plain http off localhost: the browser has no mediaDevices there
    page.evaluate(
        "Object.defineProperty(navigator, 'mediaDevices', {configurable: true, value: undefined})"
    )
    part(page, "main").click()
    page.wait_for_function("document.querySelector('[data-dictate=note]').textContent !== ''")
    assert "This page gets no microphone" in note(page) and "https" in note(page)
    assert label(page) == IDLE and part(page, "main").is_enabled()


def test_a_recorder_that_does_not_start_leaves_the_microphone(client, session, tmp_path, browser):
    page, _ = vacancy_page(browser, client, session, tmp_path)
    page.evaluate("window.mic.broken = true")
    part(page, "main").click()
    page.wait_for_function("document.querySelector('[data-dictate=note]').textContent !== ''")
    assert "cannot record" in note(page)
    assert label(page) == IDLE and part(page, "main").is_enabled()
    assert not part(page, "cancel").is_visible()
    assert page.evaluate("[window.mic.open, window.posts.length]") == [0, 0]


def test_a_recording_that_ends_by_itself_becomes_text(client, session, tmp_path, browser):
    page, _ = vacancy_page(browser, client, session, tmp_path)
    says(page, "Сказано до обрыва.")
    part(page, "main").click()
    wait_recording(page)
    # the microphone was unplugged: the browser ends the recording without a press
    page.evaluate("window.recorders[0].stop()")
    wait_box(page, "Сказано до обрыва.")
    assert page.evaluate("[window.posts.length, window.mic.open]") == [1, 0]
    assert label(page) == IDLE


def test_an_empty_recording_is_not_sent(client, session, tmp_path, browser):
    page, _ = vacancy_page(browser, client, session, tmp_path)
    page.evaluate("window.mic.empty = true")
    part(page, "main").click()
    wait_recording(page)
    part(page, "main").click()
    page.wait_for_function("document.querySelector('[data-dictate=note]').textContent !== ''")
    assert "Nothing was recorded" in note(page)
    assert label(page) == IDLE and part(page, "main").is_enabled()
    assert page.evaluate("[window.posts.length, window.mic.open]") == [0, 0]


def test_the_button_counts_and_a_long_recording_stops_by_itself(client, session, tmp_path, browser):
    o = claude_fakes.analyzed(session, tmp_path)
    page = browser.new_page()
    page.route("**/*", lambda route, request: route.abort())
    page.clock.install()
    page.set_content(client.get(f"/opportunities/{o.id}").text)
    page.evaluate(STUB)
    says(page, "Long story.")
    part(page, "main").click()
    wait_recording(page)
    wait_label(page, "■ Stop 0:00")
    page.clock.fast_forward(7_000)
    wait_label(page, "■ Stop 0:07")
    page.clock.fast_forward(65_000)
    wait_label(page, "■ Stop 1:12")
    assert page.evaluate("window.posts.length") == 0
    # ten minutes in all
    page.clock.fast_forward(528_000)
    wait_box(page, "Long story.")
    assert page.evaluate("[window.posts.length, window.mic.open]") == [1, 0]


def test_text_arriving_while_you_type_elsewhere_does_not_take_the_cursor(
    client, session, tmp_path, browser
):
    page, _ = vacancy_page(browser, client, session, tmp_path)
    page.evaluate("window.answers.push('hold')")
    part(page, "main").click()
    wait_recording(page)
    part(page, "main").click()
    page.wait_for_function("window.posts.length === 1")
    # meanwhile the user writes an event of the vacancy
    page.locator(".event-form input[name=comment]").click()
    page.keyboard.type("called")
    page.evaluate("window.pending.shift()({status: 200, body: {text: 'Spoken.'}})")
    wait_box(page, "Spoken.")
    assert page.evaluate("document.activeElement.name") == "comment"


def test_on_a_phone_the_keyboard_is_not_brought_up(client, session, tmp_path, browser):
    page, _ = vacancy_page(
        browser,
        client,
        session,
        tmp_path,
        viewport={"width": 390, "height": 800},
        has_touch=True,
        is_mobile=True,
    )
    assert page.evaluate("window.matchMedia('(pointer: coarse)').matches")
    says(page, "Вопрос по телефону.")
    part(page, "main").tap()
    wait_recording(page)
    part(page, "main").tap()
    wait_box(page, "Вопрос по телефону.")
    # a focused box would bring up the on-screen keyboard over the text just dictated
    assert page.evaluate("document.activeElement.name || null") is None
    # the button and its line fit the screen
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


def queue_page(browser, client, session, tmp_path):
    """The queue with two vacancies and the first one in the panel."""
    first = claude_fakes.analyzed(session, tmp_path)
    second = claude_fakes.vacancy(session, title="Staff Data Engineer")
    page = open_page(browser, client.get("/").text, viewport={"width": 1300, "height": 800})

    def show(o):
        panel = client.get(f"/opportunities/{o.id}/panel?tab=review").text
        page.evaluate(browser_helpers.SWAP, ["#detail", panel, "innerHTML", None])

    show(first)
    # what a key of the queue would do: a decision, a move in the list
    page.evaluate(
        """id => {
          window.decisions = [];
          document.addEventListener("click", e => {
            const b = e.target.closest("[data-state-key]");
            if (b) window.decisions.push(b.dataset.stateKey);
          }, true);
          document.getElementById("opportunity-" + id).classList.add("selected");
        }""",
        first.id,
    )
    return page, first, second, show


def selected(page):
    return page.evaluate("(document.querySelector('#queue-body .item.selected') || {}).id || null")


def test_m_starts_and_stops_and_the_other_keys_wait(client, session, tmp_path, browser):
    page, first, _, _ = queue_page(browser, client, session, tmp_path)
    says(page, "Вопрос клавишей.")
    page.keyboard.press("m")
    wait_recording(page)
    assert label(page).startswith("■ Stop")
    # the key that started it went no further
    assert page.evaluate("window.leaked") == []

    # While you speak a stray key decides nothing and moves nowhere.
    for key in ("x", "i", "a", "j", "k", "c", "d", "h", "o", "u", "z", "/", "["):
        page.keyboard.press(key)
    assert page.evaluate("[window.leaked, window.decisions]") == [[], []]
    assert selected(page) == f"opportunity-{first.id}"
    assert page.evaluate("window.recorders[0].state") == "recording"
    assert page.evaluate("document.activeElement.tagName") != "TEXTAREA"

    page.keyboard.press("m")
    wait_box(page, "Вопрос клавишей.")
    assert page.evaluate("[window.recorders.length, window.posts.length]") == [1, 1]
    # the keys are back
    page.evaluate("document.activeElement.blur()")
    page.keyboard.press("x")
    assert page.evaluate("[window.leaked, window.decisions]") == [["x"], ["x"]]


def test_m_is_a_letter_where_you_type_and_needs_no_modifier_or_dialog(
    client, session, tmp_path, browser
):
    page, _, _, _ = queue_page(browser, client, session, tmp_path)
    page.locator(BOX).click()
    page.keyboard.type("mmm")
    assert page.locator(BOX).input_value() == "mmm"
    page.evaluate("document.activeElement.blur()")
    page.keyboard.press("Control+m")
    page.keyboard.press("Alt+m")
    page.keyboard.press("Meta+m")
    # the keys of an open dialog are its own
    page.evaluate("document.getElementById('undo-dialog').showModal()")
    page.keyboard.press("m")
    page.evaluate("document.getElementById('undo-dialog').close()")
    page.wait_for_timeout(100)
    assert page.evaluate("[window.mic.asked, window.recorders.length]") == [0, 0]
    # a held key is one press: it starts a recording and does not stop it again
    page.keyboard.down("m")
    page.keyboard.down("m")
    page.keyboard.down("m")
    page.keyboard.up("m")
    wait_recording(page)
    page.wait_for_timeout(100)
    assert page.evaluate("[window.mic.asked, window.recorders[0].state]") == [1, "recording"]


@pytest.mark.parametrize("key", ["Space", "Enter"])
def test_space_and_enter_stop_a_recording(client, session, tmp_path, browser, key):
    page, first, _, _ = queue_page(browser, client, session, tmp_path)
    says(page, "Готово.")
    # started by the key, the focus is on the button: the browser's own press of it
    page.keyboard.press("m")
    wait_recording(page)
    page.keyboard.press(key)
    wait_box(page, "Готово.")
    assert page.evaluate("[window.recorders.length, window.posts.length]") == [1, 1]

    # with the focus nowhere the key stops it too, and does nothing else
    # (the box is emptied without a key: fill("") would press Delete in it)
    page.evaluate("s => { document.querySelector(s).value = ''; }", BOX)
    says(page, "Ещё раз.")
    part(page, "main").click()
    wait_recording(page)
    page.evaluate("document.activeElement.blur()")
    page.keyboard.press(key)
    wait_box(page, "Ещё раз.")
    assert page.evaluate("[window.recorders.length, window.posts.length]") == [2, 2]
    assert page.evaluate("window.leaked") == []
    assert selected(page) == f"opportunity-{first.id}"


def test_leaving_the_vacancy_ends_the_recording_and_the_text_waits_for_it(
    client, session, tmp_path, browser
):
    page, first, second, show = queue_page(browser, client, session, tmp_path)
    page.locator(BOX).fill("Вопрос:")
    page.evaluate("window.answers.push('hold')")
    part(page, "main").click()
    wait_recording(page)
    # the panel moves to another vacancy
    show(second)
    page.wait_for_function("window.posts.length === 1")
    assert page.evaluate("[window.recorders[0].state, window.mic.open]") == ["inactive", 0]
    assert label(page) == "Transcribing…" and part(page, "main").is_disabled()

    page.evaluate("window.pending.shift()({status: 200, body: {text: 'сказанное раньше.'}})")
    page.wait_for_function("document.querySelector('[data-dictate=note]').textContent !== ''")
    # not in the box of the vacancy on the screen
    assert page.locator(BOX).input_value() == ""
    assert "waits" in note(page)
    assert label(page) == IDLE and part(page, "main").is_enabled()
    # it is where it was spoken for, and the line about it is not
    show(first)
    assert page.locator(BOX).input_value() == "Вопрос: сказанное раньше."
    assert note(page) == ""
    show(second)
    assert page.locator(BOX).input_value() == ""


def test_an_emptied_panel_ends_the_recording(client, session, tmp_path, browser):
    page, _, _, _ = queue_page(browser, client, session, tmp_path)
    part(page, "main").click()
    wait_recording(page)
    # the last vacancy of the tab was decided: the queue empties the panel itself
    page.evaluate(
        "document.getElementById('detail').innerHTML = '<p>Nothing left in this tab.</p>'"
    )
    page.wait_for_function("window.posts.length === 1")
    assert page.evaluate("[window.recorders[0].state, window.mic.open]") == ["inactive", 0]


def test_an_answer_that_arrives_does_not_take_the_keys_from_a_recording(
    client, session, tmp_path, browser
):
    page, _, _, _ = queue_page(browser, client, session, tmp_path)
    says(page, "Пока Claude думал.")
    page.keyboard.press("m")
    wait_recording(page)
    # Claude answered the question before: the page goes to the end of the chat, and
    # otherwise puts the cursor into the box, where M would be a letter
    assert page.evaluate("window.jrJump('chat-box')")
    assert page.evaluate("document.activeElement.tagName") != "TEXTAREA"
    page.keyboard.press("m")
    wait_box(page, "Пока Claude думал.")
    # without a recording the jump puts the cursor into the box, as before
    page.evaluate("document.activeElement.blur()")
    page.evaluate("window.jrJump('chat-box')")
    assert page.evaluate("document.activeElement.name") == "text"


@pytest.mark.parametrize("key", ["Space", "Enter"])
def test_a_key_on_the_button_presses_it_and_does_not_open_the_page(
    client, session, tmp_path, browser, key
):
    page, first, _, _ = queue_page(browser, client, session, tmp_path)
    # Enter is "open the page of the vacancy" in the queue: not on this button
    part(page, "main").focus()
    page.keyboard.press(key)
    wait_recording(page)
    assert page.evaluate("window.leaked") == []
    assert page.evaluate("window.mic.asked") == 1
    assert selected(page) == f"opportunity-{first.id}"


def test_m_does_not_record_for_a_chat_that_is_not_shown(client, session, tmp_path, browser):
    first = claude_fakes.analyzed(session, tmp_path)
    # a narrow window shows the list alone: the panel is there, hidden
    page = open_page(browser, client.get("/").text, viewport={"width": 800, "height": 800})
    panel = client.get(f"/opportunities/{first.id}/panel?tab=review").text
    page.evaluate(browser_helpers.SWAP, ["#detail", panel, "innerHTML", None])
    assert not part(page, "main").is_visible()
    page.keyboard.press("m")
    page.wait_for_timeout(100)
    assert page.evaluate("[window.mic.asked, window.recorders.length]") == [0, 0]

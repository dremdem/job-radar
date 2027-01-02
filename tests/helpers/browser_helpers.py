"""Where the headless Chromium of the browser tests lives, and how a test redraws a part
of the page the way htmx does.

Shared by the tests of several modules; see test_chat_keys.py for how it is used.
"""

import pathlib

CHROME = pathlib.Path.home() / ".cache/ms-playwright/chromium-1228/chrome-linux64/chrome"

# htmx is not loaded in the browser tests (no network), so a test swaps the new HTML in
# itself and fires what htmx fires around a swap: htmx:beforeSwap on the target, then
# htmx:afterSwap and htmx:afterSettle. Arguments: the selector of the target, the new
# HTML, "outerHTML" or "innerHTML", and the request it answers ({verb, path}; null for a
# plain GET). It returns the name of the field that has the focus right after
# htmx:afterSwap: htmx fires htmx:afterSettle 20 ms later, and a key pressed in between
# goes to whatever has the focus then.
SWAP = """([selector, html, how, request]) => {
  const target = document.querySelector(selector);
  const detail = {target, shouldSwap: true, requestConfig: request || {verb: "get", path: ""}};
  target.dispatchEvent(new CustomEvent("htmx:beforeSwap", {bubbles: true, detail}));
  if (how === "innerHTML") target.innerHTML = html; else target.outerHTML = html;
  document.body.dispatchEvent(new CustomEvent("htmx:afterSwap", {bubbles: true, detail}));
  const focused = document.activeElement && document.activeElement.name || null;
  document.body.dispatchEvent(new CustomEvent("htmx:afterSettle", {bubbles: true, detail}));
  return focused;
}"""


def claude_section(html: str) -> str:
    """The Claude section of a page or of a panel, as the server draws it."""
    start = html.index('<section id="claude-section"')
    return html[start : html.index("</section>", start) + len("</section>")]

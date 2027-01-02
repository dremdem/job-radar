"""The dictation API of the web UI and the Dictate button of the chat (docs/dictation.md).

``POST /api/dictation`` takes a recording as its body and answers with the text. The
speech-to-text service is a fake transcriber here; its socket protocol is tested in
test_dictation.py and the button itself, in a browser, in test_chat_dictation.py.
"""

import asyncio
import collections.abc as cabc

import claude_fakes
import dictation_fakes
import fastapi
import fastapi.testclient as fastapi_testclient
import pytest

import job_radar.ai.claude.analysis as claude_analysis
import job_radar.ai.dictation as ai_dictation
import job_radar.config as config
import job_radar.web.app as web_app
import job_radar.web.routes.dictation as routes_dictation

AUDIO = b"\x1aE\xdf\xa3 a recording"
WEBM = {"Content-Type": "audio/webm;codecs=opus"}


@pytest.fixture
def transcriber() -> dictation_fakes.FakeTranscriber:
    return dictation_fakes.FakeTranscriber("Как ответить про TensorFlow?")


@pytest.fixture
def client(
    engine, database_url, tmp_path, transcriber
) -> cabc.Iterator[fastapi_testclient.TestClient]:
    """The web app with the fake transcriber in place of the real service."""
    with dictation_fakes.client(database_url, tmp_path, transcriber) as client:
        yield client


def test_a_recording_comes_back_as_text(client, transcriber):
    response = client.post("/api/dictation", content=AUDIO, headers=WEBM)
    assert response.status_code == 200
    assert response.json() == {"text": "Как ответить про TensorFlow?"}
    # the recording untouched, in the default language of the explanations
    assert transcriber.calls == [(AUDIO, "ru")]


def test_the_language_is_the_one_of_the_explanations(client, session, transcriber):
    claude_analysis.save_claude_settings(
        session, claude_analysis.ClaudeSettings(language="English")
    )
    assert client.post("/api/dictation", content=AUDIO, headers=WEBM).status_code == 200
    assert transcriber.calls == [(AUDIO, "en")]


@pytest.mark.parametrize(
    "content_type", ["audio/ogg;codecs=opus", "application/octet-stream", "application/json", ""]
)
def test_the_body_is_the_recording_whatever_it_is_called(client, transcriber, content_type):
    # a recording is never read as JSON or as a form
    headers = {"Content-Type": content_type} if content_type else {}
    response = client.post("/api/dictation", content=AUDIO, headers=headers)
    assert response.status_code == 200
    assert transcriber.calls == [(AUDIO, "ru")]


def test_an_empty_recording_is_refused(client, transcriber):
    response = client.post("/api/dictation", content=b"", headers=WEBM)
    assert response.status_code == 400
    assert "empty" in response.json()["detail"]
    assert transcriber.calls == []


def test_a_recording_over_the_limit_is_refused(client, transcriber, monkeypatch):
    monkeypatch.setattr(routes_dictation, "AUDIO_LIMIT", 10)
    assert client.post("/api/dictation", content=b"0123456789", headers=WEBM).status_code == 200
    response = client.post("/api/dictation", content=b"0123456789+", headers=WEBM)
    assert response.status_code == 413
    assert "too long" in response.json()["detail"]
    # a body that does not say its length up front is counted while it arrives
    chunks = iter([b"01234", b"56789", b"+"])
    assert client.post("/api/dictation", content=chunks, headers=WEBM).status_code == 413
    assert len(transcriber.calls) == 1


def test_a_recording_that_stops_arriving_is_refused_not_crashed_on():
    # the page was closed in the middle of the upload
    async def receive() -> dict:
        return {"type": "http.disconnect"}

    scope = {"type": "http", "method": "POST", "path": "/api/dictation", "headers": []}
    with pytest.raises(fastapi.HTTPException) as caught:
        asyncio.run(routes_dictation.recording(fastapi.Request(scope, receive)))
    assert caught.value.status_code == 400


def test_the_page_of_another_site_is_refused(client, transcriber):
    # Any site open in the browser can make it post here; the browser names that site.
    foreign = WEBM | {"Origin": "https://evil.example"}
    response = client.post("/api/dictation", content=AUDIO, headers=foreign)
    assert response.status_code == 403
    assert transcriber.calls == []
    # the app's own page, at whatever address it was opened
    own = WEBM | {"Origin": "http://testserver"}
    assert client.post("/api/dictation", content=AUDIO, headers=own).status_code == 200
    behind_a_proxy = WEBM | {"Origin": "https://box.example.ts.net", "Host": "box.example.ts.net"}
    assert client.post("/api/dictation", content=AUDIO, headers=behind_a_proxy).status_code == 200
    # the same host on another port is another site
    other_port = WEBM | {"Origin": "http://testserver:8001"}
    assert client.post("/api/dictation", content=AUDIO, headers=other_port).status_code == 403
    assert len(transcriber.calls) == 2


def test_without_the_service_the_answer_says_so(client, transcriber):
    transcriber.error = ai_dictation.Unavailable("The dictation service is not running.")
    response = client.post("/api/dictation", content=AUDIO, headers=WEBM)
    assert response.status_code == 503
    assert response.json() == {"detail": "The dictation service is not running."}


def test_a_failing_service_says_why(client, transcriber):
    transcriber.error = ai_dictation.DictationError("The dictation service failed: bad audio.")
    response = client.post("/api/dictation", content=AUDIO, headers=WEBM)
    assert response.status_code == 502
    assert response.json() == {"detail": "The dictation service failed: bad audio."}


def chat_form(html: str) -> str:
    start = html.index('<form id="chat-box"')
    return html[start : html.index("</form>", start)]


def test_the_button_is_drawn_only_with_the_service(client, session, transcriber):
    o = claude_fakes.vacancy(session)
    for path in (f"/opportunities/{o.id}", f"/opportunities/{o.id}/claude"):
        form = chat_form(client.get(path).text)
        assert 'data-dictate="main"' in form and "🎤 Dictate" in form
        # it sits in the chat form without sending it
        assert form.count('type="submit"') == 1
    transcriber.available = False
    for path in (f"/opportunities/{o.id}", f"/opportunities/{o.id}/claude"):
        assert "data-dictate" not in chat_form(client.get(path).text)


def test_the_real_client_is_wired_by_default(engine, database_url, tmp_path, session):
    settings = config.Settings(database_url=database_url)
    # the tests' own socket path (conftest), never the developer's service
    assert settings.dictation_socket == tmp_path / "dictation.sock"
    app = web_app.create_app(settings, start_worker=False)
    assert isinstance(app.state.transcriber, ai_dictation.Transcriber)
    assert app.state.transcriber.path == settings.dictation_socket
    o = claude_fakes.vacancy(session)
    with fastapi_testclient.TestClient(app) as client:
        # no socket there: no button, and a recording is answered with the reason
        assert "data-dictate" not in chat_form(client.get(f"/opportunities/{o.id}").text)
        response = client.post("/api/dictation", content=AUDIO, headers=WEBM)
    assert response.status_code == 503
    assert "not running" in response.json()["detail"]

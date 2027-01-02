"""Route of the Dictate button of the Claude chat: a recording in, its text out.

``POST /api/dictation`` takes the recording as the body of the request, whatever the
content type says, hands it to the speech-to-text service (job_radar.ai.dictation) in the
language of the explanations and answers ``{"text": ...}``. ``recording`` reads that body
under ``AUDIO_LIMIT`` and only from the app's own pages (``same_origin``). A failure is
answered with a ``detail`` the page shows as it is: 503 when the service is not there,
502 when it failed. Neither the recording nor the text is stored or logged. See
docs/dictation.md.

Usage:
    import job_radar.web.routes.dictation as routes_dictation
"""

import typing as t
import urllib.parse

import fastapi
import starlette.requests as starlette_requests

import job_radar.ai.claude.analysis as claude_analysis
import job_radar.ai.dictation as ai_dictation
import job_radar.web.deps as web_deps

router = fastapi.APIRouter()
# The page stops a recording at ten minutes, a few megabytes of Opus; this is for a
# request that is not the page's.
AUDIO_LIMIT = 32 << 20
TOO_LONG = "The recording is too long."


def same_origin(request: fastapi.Request) -> bool:
    """Whether the request comes from a page of this app, or from no page at all.

    Any site open in the browser can make it post here. The browser names the site of
    the page in ``Origin`` on every such request, and a script cannot change that; the
    proxy in front of the app (docs/usage.md#one-address-tailscale) passes the ``Host``
    the page was opened with, so the two agree for the app's own pages only. A program
    that is not a browser sends no ``Origin`` and is let in: it could reach the
    service itself.
    """
    origin = request.headers.get("origin")
    if origin is None:
        return True
    host = request.headers.get("host", "").strip().lower()
    return bool(host) and urllib.parse.urlsplit(origin).netloc.lower() == host


async def recording(request: fastapi.Request) -> bytes:
    """The body of the request, which is the recording: never read as a form or as JSON,
    and never past the limit, whether the request says its length or not."""
    if not same_origin(request):
        raise fastapi.HTTPException(403, "A recording is taken only from Job Radar's own page.")
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > AUDIO_LIMIT:
        raise fastapi.HTTPException(413, TOO_LONG)
    audio = bytearray()
    try:
        async for chunk in request.stream():
            audio += chunk
            if len(audio) > AUDIO_LIMIT:
                raise fastapi.HTTPException(413, TOO_LONG)
    except starlette_requests.ClientDisconnect as e:
        # the page was closed in the middle of the upload
        raise fastapi.HTTPException(400, "The recording did not arrive whole.") from e
    if not audio:
        raise fastapi.HTTPException(400, "The recording is empty.")
    return bytes(audio)


@router.post("/api/dictation")
def dictate(
    audio: t.Annotated[bytes, fastapi.Depends(recording)],
    transcriber: web_deps.TranscriberDep,
    session: web_deps.SessionDep,
) -> dict[str, str]:
    language = ai_dictation.language_code(claude_analysis.load_claude_settings(session).language)
    # The recognition takes seconds: the database does not wait for it.
    session.close()
    try:
        return {"text": transcriber.transcribe(audio, language)}
    except ai_dictation.Unavailable as e:
        raise fastapi.HTTPException(503, str(e)) from e
    except ai_dictation.DictationError as e:
        raise fastapi.HTTPException(502, str(e)) from e

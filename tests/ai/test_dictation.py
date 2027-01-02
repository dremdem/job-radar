"""The client of the dictation service (docs/dictation.md): what it sends over the Unix
socket, what it makes of the answer, and every way the service can let a request down.

The service here is a stand-in that speaks the real protocol; no model is loaded.
"""

import collections.abc as cabc
import json
import pathlib
import tempfile

import dictation_fakes
import pytest

import job_radar.ai.dictation as ai_dictation
import job_radar.config as config

AUDIO = b"\x1aE\xdf\xa3 a recording"


@pytest.fixture
def socket_path() -> cabc.Iterator[pathlib.Path]:
    """A place for a socket. Not under tmp_path: the path of a Unix socket is at most
    about a hundred bytes long, and pytest's folders are longer."""
    with tempfile.TemporaryDirectory(prefix="jr") as folder:
        yield pathlib.Path(folder) / "dictation.sock"


@pytest.fixture
def service(socket_path) -> cabc.Iterator[cabc.Callable[..., dictation_fakes.FakeService]]:
    started = []

    def start(answer: bytes | None, hold: bool = False) -> dictation_fakes.FakeService:
        started.append(dictation_fakes.FakeService(socket_path, answer, hold))
        return started[-1]

    yield start
    for fake in started:
        fake.close()


def test_sends_the_recording_and_the_language_and_returns_the_text(service, socket_path):
    fake = service(dictation_fakes.says("  как ответить про TensorFlow?  "))
    transcriber = ai_dictation.Transcriber(socket_path)
    assert transcriber.available
    assert transcriber.transcribe(AUDIO, "ru") == "как ответить про TensorFlow?"
    # the header carries the language, the recording follows untouched
    assert fake.requests == [({"language": "ru"}, AUDIO)]


def test_silence_is_an_empty_text_not_a_failure(service, socket_path):
    service(dictation_fakes.says(""))
    assert ai_dictation.Transcriber(socket_path).transcribe(AUDIO, "en") == ""


def test_without_a_socket_there_is_no_service(socket_path):
    transcriber = ai_dictation.Transcriber(socket_path)
    assert not transcriber.available
    with pytest.raises(ai_dictation.Unavailable, match="not running"):
        transcriber.transcribe(AUDIO, "ru")


def test_a_socket_nobody_listens_on_is_no_service_either(service, socket_path):
    # what a service that was killed leaves behind: the file, and nothing behind it
    service(dictation_fakes.says("late")).close()
    transcriber = ai_dictation.Transcriber(socket_path)
    assert transcriber.available
    with pytest.raises(ai_dictation.Unavailable, match="not running"):
        transcriber.transcribe(AUDIO, "ru")


def test_a_file_that_is_not_a_socket_is_not_a_service(socket_path):
    socket_path.write_text("not a socket")
    transcriber = ai_dictation.Transcriber(socket_path)
    assert not transcriber.available
    with pytest.raises(ai_dictation.Unavailable):
        transcriber.transcribe(AUDIO, "ru")


def test_an_error_answer_carries_the_reason(service, socket_path):
    service(json.dumps({"error": "ffmpeg could not read the audio"}).encode())
    with pytest.raises(ai_dictation.DictationError, match="ffmpeg could not read") as caught:
        ai_dictation.Transcriber(socket_path).transcribe(AUDIO, "ru")
    # the service is there, it only failed on this recording
    assert not isinstance(caught.value, ai_dictation.Unavailable)


# whisperx answers a recording it cannot decode with the whole output of ffmpeg
FFMPEG = """Failed to load audio: ffmpeg version 6.1.1 Copyright (c) 2000-2023 the FFmpeg developers
  built with gcc 13
  configuration: --enable-gpl --enable-libopus

/tmp/tmpk2j4.wav:   Invalid data found when processing input

"""


@pytest.mark.parametrize(
    ("error", "shown"),
    [
        (FFMPEG, "/tmp/tmpk2j4.wav: Invalid data found when processing input"),
        ("x" * 5000, "x" * 199 + "…"),
        (" \n ", "no reason given"),
    ],
)
def test_the_reason_of_a_failure_fits_one_line(service, socket_path, error, shown):
    service(json.dumps({"error": error}).encode())
    with pytest.raises(ai_dictation.DictationError) as caught:
        ai_dictation.Transcriber(socket_path).transcribe(AUDIO, "ru")
    assert str(caught.value) == f"The dictation service failed: {shown}"


@pytest.mark.parametrize("answer", [None, b"not json", b'["text"]', b'{"text": 5}'])
def test_a_hang_up_and_garbage_are_failures(service, socket_path, answer):
    service(answer)
    with pytest.raises(ai_dictation.DictationError) as caught:
        ai_dictation.Transcriber(socket_path).transcribe(AUDIO, "ru")
    assert not isinstance(caught.value, ai_dictation.Unavailable)


def test_a_service_that_does_not_answer_is_given_up_on(service, socket_path):
    service(None, hold=True)
    with pytest.raises(ai_dictation.DictationError, match="did not answer"):
        ai_dictation.Transcriber(socket_path, timeout=0.2).transcribe(AUDIO, "ru")


def test_the_language_of_the_explanations_is_the_language_of_the_speech():
    assert ai_dictation.language_code("Russian") == "ru"
    assert ai_dictation.language_code("English") == "en"
    # a language the service was not told about: let it find out
    assert ai_dictation.language_code("Klingon") == "auto"


def test_the_default_socket_is_the_one_of_voice_paste(monkeypatch):
    monkeypatch.delenv("JOB_RADAR_DICTATION_SOCKET")
    default = config.Settings().dictation_socket
    assert str(default) == "~/.local/state/voice-paste/docker-transcribe.sock"
    # the client reads it from the home folder
    path = ai_dictation.Transcriber(default).path
    assert path.is_absolute() and "~" not in str(path)
    assert path.parts[-3:] == ("state", "voice-paste", "docker-transcribe.sock")


def test_the_socket_is_a_setting(monkeypatch, socket_path):
    monkeypatch.setenv("JOB_RADAR_DICTATION_SOCKET", str(socket_path))
    assert config.Settings().dictation_socket == socket_path

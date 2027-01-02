"""The client of the speech-to-text service behind the Dictate button of the Claude chat.

Job Radar loads no model. ``Transcriber`` hands one recording to a service that already
runs on the machine and keeps a model warm, over the service's Unix socket, and returns
the recognized text. ``Unavailable`` says that there is no service to ask and
``DictationError`` that the recording did not become a text; both carry a message written
for the user. ``language_code`` turns the language of the explanations (Settings) into the
code the service takes, and ``SpeechToText`` is what the web app needs from all this, so
tests pass a fake. The protocol is the one of the whisper container of voice-paste; see
docs/dictation.md.

Usage:
    import job_radar.ai.dictation as ai_dictation
"""

import json
import pathlib
import socket
import struct
import typing as t

NOT_RUNNING = "The dictation service is not running."
NOT_A_TEXT = "The dictation service sent an answer that is not a text."
# The language of the explanations, as Settings names it, and the service's code for it.
LANGUAGE_CODES = {"Russian": "ru", "English": "en"}
# An answer is a text of a few sentences. Anything far bigger is not of this protocol,
# and is not read into memory.
ANSWER_LIMIT = 4 << 20
# A reason longer than this is cut: it is shown in one line under the buttons.
REASON_LIMIT = 200


class DictationError(Exception):
    """The recording did not become a text. The message says why, in words the page
    shows to the user."""


class Unavailable(DictationError):
    """There is no service to ask: its socket is not there, or nobody listens on it."""


class SpeechToText(t.Protocol):
    """What the web app needs for a dictation; tests pass a fake."""

    @property
    def available(self) -> bool: ...

    def transcribe(self, audio: bytes, language: str) -> str: ...


def language_code(language: str) -> str:
    """The service's code of a language of the explanations; ``auto``, which leaves the
    service to find out itself, for a language it was not told about."""
    return LANGUAGE_CODES.get(language, "auto")


def _reason(error: str) -> str:
    """What a failed service said, fit for one line. Its error is often the whole output
    of ffmpeg, which starts with a banner and ends with the reason."""
    lines = [" ".join(line.split()) for line in error.splitlines()]
    last = next((line for line in reversed(lines) if line), "no reason given")
    return last if len(last) <= REASON_LIMIT else last[: REASON_LIMIT - 1] + "…"


def _receive(connection: socket.socket, size: int) -> bytes:
    """Exactly ``size`` bytes from the socket; ``EOFError`` when the other side hangs up
    before that."""
    data = b""
    while len(data) < size:
        chunk = connection.recv(size - len(data))
        if not chunk:
            raise EOFError
        data += chunk
    return data


class Transcriber:
    """Speech to text through the service behind one Unix socket. One instance serves
    the whole web app; every recording goes over a connection of its own."""

    def __init__(self, path: pathlib.Path | str, timeout: float = 120):
        self.path = pathlib.Path(path).expanduser()
        # seconds to wait for the service at each step of one recording
        self.timeout = timeout

    @property
    def available(self) -> bool:
        """Whether the socket of the service is there. A service that was killed leaves
        its socket behind, so ``transcribe`` may still find nobody."""
        return self.path.is_socket()

    def transcribe(self, audio: bytes, language: str) -> str:
        """The text of one recording, empty for silence. ``audio`` is in any format the
        service decodes, ``language`` a code from ``language_code``."""
        if not self.available:
            raise Unavailable(NOT_RUNNING)
        header = json.dumps({"language": language}).encode()
        request = struct.pack(">I", len(header)) + header + struct.pack(">I", len(audio)) + audio
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                connection.settimeout(self.timeout)
                try:
                    connection.connect(str(self.path))
                except (FileNotFoundError, ConnectionRefusedError) as e:
                    raise Unavailable(NOT_RUNNING) from e
                connection.sendall(request)
                size = struct.unpack(">I", _receive(connection, 4))[0]
                if size > ANSWER_LIMIT:
                    raise DictationError(NOT_A_TEXT)
                payload = _receive(connection, size)
        except TimeoutError as e:
            raise DictationError(
                f"The dictation service did not answer in {self.timeout:g} s."
            ) from e
        except EOFError as e:
            raise DictationError("The dictation service hung up without an answer.") from e
        except OSError as e:
            reason = e.strerror or type(e).__name__
            raise DictationError(f"The dictation service could not be reached: {reason}.") from e
        try:
            answer = json.loads(payload)
        except ValueError as e:
            raise DictationError(NOT_A_TEXT) from e
        if isinstance(answer, dict) and isinstance(answer.get("error"), str):
            raise DictationError(f"The dictation service failed: {_reason(answer['error'])}")
        if not isinstance(answer, dict) or not isinstance(answer.get("text"), str):
            raise DictationError(NOT_A_TEXT)
        return answer["text"].strip()

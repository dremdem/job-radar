"""Stand-ins for the dictation service: one that speaks its socket protocol, and a
transcriber object for the web tests.

Shared by the tests of several modules; see test_dictation.py for how it is used.
"""

import collections.abc as cabc
import contextlib
import json
import pathlib
import socket
import struct
import threading

import fastapi.testclient as fastapi_testclient

import job_radar.config as config
import job_radar.web.app as web_app


def says(text: str) -> bytes:
    """The payload the real service sends for that text."""
    return json.dumps({"text": text}).encode()


class FakeService:
    """A dictation service on a Unix socket. It records every request and answers with
    the given payload; ``None`` hangs up without an answer, and ``hold`` keeps the
    connection open without ever answering."""

    def __init__(self, path: pathlib.Path, answer: bytes | None, hold: bool = False):
        self.path, self.answer, self.hold = path, answer, hold
        self.requests: list[tuple[dict, bytes]] = []
        self.released = threading.Event()
        self.stopped = threading.Event()
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.server.bind(str(path))
        self.server.listen(4)
        # A thread that waits in accept() keeps the socket answering after close(), so
        # it looks up from the wait to see whether it was stopped.
        self.server.settimeout(0.02)
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self) -> None:
        while not self.stopped.is_set():
            try:
                connection, _ = self.server.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            with connection:
                try:
                    header = self._message(connection)
                    audio = self._message(connection)
                except EOFError:
                    continue
                self.requests.append((json.loads(header), audio))
                if self.hold:
                    self.released.wait(5)
                elif self.answer is not None:
                    connection.sendall(struct.pack(">I", len(self.answer)) + self.answer)

    @staticmethod
    def _message(connection: socket.socket) -> bytes:
        def receive(size: int) -> bytes:
            data = b""
            while len(data) < size:
                chunk = connection.recv(size - len(data))
                if not chunk:
                    raise EOFError
                data += chunk
            return data

        return receive(struct.unpack(">I", receive(4))[0])

    def close(self) -> None:
        """Stop listening; the socket file stays, as after a service that was killed."""
        self.stopped.set()
        self.released.set()
        self.thread.join(5)
        self.server.close()


class FakeTranscriber:
    """What the web app asks for a text: returns the given one, or raises the given
    error, and remembers what it was asked."""

    def __init__(self, text: str = "", error: Exception | None = None, available: bool = True):
        self.text, self.error, self.available = text, error, available
        self.calls: list[tuple[bytes, str]] = []

    def transcribe(self, audio: bytes, language: str) -> str:
        self.calls.append((audio, language))
        if self.error is not None:
            raise self.error
        return self.text


@contextlib.contextmanager
def client(
    database_url: str, tmp_path: pathlib.Path, transcriber: FakeTranscriber
) -> cabc.Iterator[fastapi_testclient.TestClient]:
    """The web app of the tests (see conftest.py) with this transcriber in place of the
    real service."""
    settings = config.Settings(
        database_url=database_url,
        capture_debug_dir=tmp_path / "debug",
        profile=tmp_path / "profile.yaml",
        cv_path=tmp_path / "cv.md",
        cv_dir=tmp_path / "cvs",
    )
    app = web_app.create_app(settings, start_worker=False, transcriber=transcriber)
    with fastapi_testclient.TestClient(app) as test_client:
        yield test_client

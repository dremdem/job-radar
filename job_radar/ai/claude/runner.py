"""Run ``claude -p`` on the user's subscription: no API key, JSON out.

``ClaudeCli`` starts Claude Code in print mode without tools (web search only in the
chat), passes the prompt and returns a ``Reply`` with the text, the structured answer and
the session id to continue. Claude Code ignores ``--system-prompt`` when it resumes a
session, so a resumed run (the vacancy chat) gets its instructions at the start of the
message instead (``with_instructions``, #48). ``Runner`` is the interface the workers
use, so tests pass a fake. ``is_transient`` tells errors worth a retry, ``is_usage_limit``
the ones that mean the subscription's limit. See docs/claude.md.

Usage:
    import job_radar.ai.claude.runner as claude_runner
"""

import dataclasses
import json
import os
import pathlib
import re
import subprocess
import typing as t

# Never let Claude Code fall back to paid API billing (docs/claude.md#how-it-runs).
_PAID_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")

# The workdir is inside the repository: without this Claude Code adds the developer's own
# auto-memory (MEMORY.md) to every session, and the chat takes it for its memory (#48).
_QUIET_ENV = {"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}


# Worth another attempt: the next run usually works (docs/claude.md, #113).
_TRANSIENT = re.compile(
    r"error_max_structured_output_retries|error_during_execution|overloaded|rate.?limit"
    r"|\b5\d\d\b|timed? ?out|no answer in|temporarily|try again",
    re.IGNORECASE,
)


# The chat may search the web, but never open these: the project does not fetch them (#213).
# Claude Code needs both forms: a bare domain does not cover its subdomains.
WEB_TOOLS = "WebSearch,WebFetch"
BLOCKED_DOMAINS = ("linkedin.com", "lnkd.in", "licdn.com", "hh.ru", "hh.kz", "headhunter.ru")
WEB_DENIED = [f"WebFetch(domain:{p}{d})" for d in BLOCKED_DOMAINS for p in ("", "*.")]


def with_instructions(system: str, prompt: str) -> str:
    """The message of a resumed run: Job Radar's instructions first, then the prompt.

    ``--resume`` keeps the system prompt the session started with and drops a new one, so
    the chat's rules and the current memory travel in the message itself (#48).
    """
    return (
        "<job-radar-instructions>\n"
        "Instructions from Job Radar for this answer. They replace the system prompt the "
        "conversation started with wherever the two differ.\n\n"
        f"{system}\n"
        "</job-radar-instructions>\n\n"
        f"{prompt}"
    )


# The subscription's limit: waiting a few seconds will not help (#197).
_USAGE_LIMIT = re.compile(r"usage limit|rate.?limit|\b429\b|too many requests", re.IGNORECASE)


def is_transient(message: str) -> bool:
    return bool(_TRANSIENT.search(message))


def is_usage_limit(message: str) -> bool:
    """Whether an error says the subscription's limit is reached: the run is worth
    another try later, not at once."""
    return bool(_USAGE_LIMIT.search(message))


class ClaudeError(Exception):
    """Claude Code failed or returned no usable answer."""

    def __init__(self, message: str, *, transient: bool = False):
        super().__init__(message)
        self.transient = transient


@dataclasses.dataclass(frozen=True)
class Reply:
    """One answer of ``claude -p``: text, structured part, session id and cost."""

    text: str
    structured: dict[str, t.Any] | None
    session_id: str | None
    cost_usd: float | None


class Runner(t.Protocol):
    """What the workers need from Claude: one prompt in, one ``Reply`` out."""

    def run(
        self,
        prompt: str,
        *,
        system: str,
        model: str,
        schema: dict[str, t.Any] | None = None,
        session_id: str | None = None,
        resume: str | None = None,
        web: bool = False,
    ) -> Reply: ...


class ClaudeCli:
    """Runs the ``claude`` command line in print mode as a subprocess."""

    def __init__(self, command: str, workdir: pathlib.Path, timeout: float = 600):
        self.command = command.split()
        self.workdir = workdir
        self.timeout = timeout

    def run(
        self,
        prompt: str,
        *,
        system: str,
        model: str,
        schema: dict[str, t.Any] | None = None,
        session_id: str | None = None,
        resume: str | None = None,
        web: bool = False,
    ) -> Reply:
        tools = [
            "--tools",
            WEB_TOOLS,
            "--allowedTools",
            WEB_TOOLS,
            "--disallowedTools",
            *WEB_DENIED,
        ]
        args = [
            *self.command,
            "-p",
            "--output-format",
            "json",
            "--model",
            model,
            *(tools if web else ["--tools", ""]),
            "--strict-mcp-config",
            "--setting-sources",
            "",
        ]
        if resume:
            prompt = with_instructions(system, prompt)
        else:
            args += ["--system-prompt", system]
        if schema is not None:
            args += ["--json-schema", json.dumps(schema)]
        if session_id:
            args += ["--session-id", session_id]
        if resume:
            args += ["--resume", resume]
        env = {k: v for k, v in os.environ.items() if k not in _PAID_ENV} | _QUIET_ENV
        self.workdir.mkdir(parents=True, exist_ok=True)
        try:
            done = subprocess.run(
                args,
                input=prompt,
                capture_output=True,
                text=True,
                cwd=self.workdir,
                env=env,
                timeout=self.timeout,
            )
        except FileNotFoundError as e:
            raise ClaudeError(
                f"`{self.command[0]}` not found: install and log in to Claude Code"
            ) from e
        except subprocess.TimeoutExpired as e:
            raise ClaudeError(f"no answer in {self.timeout:.0f} s", transient=True) from e
        try:
            data = json.loads(done.stdout)
        except ValueError as e:
            detail = (done.stderr or done.stdout or "").strip()[-300:]
            message = f"claude exited with {done.returncode}: {detail}"
            raise ClaudeError(message, transient=is_transient(detail)) from e
        if data.get("is_error") or done.returncode != 0:
            message = str(data.get("result") or data.get("subtype") or done.returncode)
            subtype = str(data.get("subtype") or "")
            raise ClaudeError(message, transient=is_transient(f"{subtype} {message}"))
        return Reply(
            text=str(data.get("result") or ""),
            structured=data.get("structured_output"),
            session_id=data.get("session_id"),
            cost_usd=data.get("total_cost_usd"),
        )

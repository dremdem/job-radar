"""One set of groups for every reason a vacancy was dropped.

A vacancy leaves the queue for a reason that comes from one of three origins, each with
its own wording: a reason you gave by hand (``OpportunityNote.kind`` and ``detail``), an
auto-ignore rule (the text in ``Opportunity.auto_ignore_reason``, written by
``review.auto_ignore``) and Claude's ``skip`` verdict (``ignore_reason`` in its analysis).
``from_note``, ``from_rule`` and ``from_claude`` turn each into the same ``Reason``: a
group from ``GROUPS``, an optional detail (a country, a technology, a language) and the
origin. The analytics count from here (docs/analytics.md#ignore-reasons).

Usage:
    import job_radar.review.reasons as review_reasons
"""

import dataclasses
import re
import typing as t

import job_radar.models as models

# The groups, in the order the page lists equal ones: key -> label.
GROUPS: dict[str, str] = {
    "location": "Location",
    "work_format": "Work format",
    "language": "Language",
    "stack": "Stack",
    "seniority": "Seniority",
    "salary": "Salary",
    "contract": "Contract",
    "company": "Company history",
    "closed": "Vacancy closed",
    "other": "Other",
    "none": "No reason given",
}
# Where a reason comes from: key -> label.
HAND = "hand"
RULE = "rule"
CLAUDE = "claude"
ORIGINS: dict[str, str] = {HAND: "By hand", RULE: "Rules", CLAUDE: "Claude"}

_NOTE_GROUP = {
    models.NoteKind.ONLY_LOCATION: "location",
    models.NoteKind.LANGUAGE: "language",
    models.NoteKind.STACK: "stack",
    models.NoteKind.SENIORITY: "seniority",
    models.NoteKind.SALARY: "salary",
    models.NoteKind.CONTRACT: "contract",
    models.NoteKind.WORK_FORMAT: "work_format",
    models.NoteKind.OTHER: "other",
}
# Claude's kinds (ai/claude/prompt.py) are the groups already; "none" is no reason.
_CLAUDE_GROUPS = {"location", "work_format", "language", "stack", "seniority", "salary", "contract"}
# The texts review.auto_ignore writes, most specific first: pattern -> (group, detail).
# A detail of None takes the first group of the pattern.
_RULES: list[tuple[re.Pattern[str], str, str | None]] = [
    (re.compile(r"^vacancy not available$"), "closed", "not available"),
    (re.compile(r"^not accepting applications$"), "closed", "not accepting applications"),
    (re.compile(r"^country: (.+?) \(.*\)$"), "location", None),
    (re.compile(r"^country: (.+)$"), "location", None),
    (re.compile(r"^.+ rejected you on \d{4}-\d{2}-\d{2}$"), "company", "rejected you"),
    (re.compile(r"^applied to .+ on \d{4}-\d{2}-\d{2}$"), "company", "already applied"),
    (
        re.compile(r"^ignored another .+ vacancy on \d{4}-\d{2}-\d{2}$"),
        "company",
        "ignored another vacancy",
    ),
    (re.compile(r"^stack in title: (.+)$"), "stack", None),
    (re.compile(r"^no Python in the description$"), "stack", "no Python"),
    (re.compile(r"^hybrid / on-site$"), "work_format", "hybrid / on-site"),
    (re.compile(r"^language: (.+)$"), "language", None),
    (re.compile(r"^AI: hybrid / on-site$"), "work_format", "hybrid / on-site"),
    (re.compile(r"^AI: on-site$"), "work_format", "on-site"),
    (re.compile(r"^AI: only for (.+)$"), "location", None),
]
_CLAUDE_RULE = re.compile(r"^Claude: (?P<kind>[^:]+?)(?:: (?P<detail>.+))?$")
_CLAUDE_LABELS = {"hybrid / on-site": "work_format", "skip": "none"}


@dataclasses.dataclass(frozen=True)
class Reason:
    """Why a vacancy was dropped: the group, what exactly (a country, a technology; empty
    when nothing was named) and where the reason comes from."""

    group: str
    detail: str
    origin: str


def _clean(detail: str | None) -> str:
    return " ".join((detail or "").split())


def from_note(kind: models.NoteKind, detail: str | None) -> Reason | None:
    """The reason you gave by hand; None for a free note, which is not a reason."""
    group = _NOTE_GROUP.get(kind)
    return Reason(group, _clean(detail), HAND) if group else None


def from_rule(text: str | None) -> Reason:
    """The reason an auto-ignore rule wrote. A text no pattern knows is "other" with the
    text as its detail, so a new rule shows up on the page instead of vanishing."""
    text = _clean(text)
    if not text:
        return Reason("none", "", RULE)
    if found := _CLAUDE_RULE.match(text):
        kind = found["kind"].strip()
        group = _CLAUDE_LABELS.get(kind, kind if kind in _CLAUDE_GROUPS else "other")
        return Reason(group, _clean(found["detail"]), CLAUDE)
    for pattern, group, detail in _RULES:
        if found := pattern.match(text):
            return Reason(group, _clean(found[1]) if detail is None else detail, RULE)
    return Reason("other", text, RULE)


def from_claude(result: t.Any) -> Reason | None:
    """The main reason of Claude's ``skip`` verdict; None when the verdict is not ``skip``
    (or there is no analysis)."""
    if not isinstance(result, dict) or result.get("verdict") != "skip":
        return None
    reason = result.get("ignore_reason")
    kind = reason.get("kind") if isinstance(reason, dict) else None
    if kind in _CLAUDE_GROUPS:
        return Reason(kind, _clean(reason.get("detail")), CLAUDE)
    if kind == "other":
        return Reason("other", _clean(reason.get("detail")), CLAUDE)
    return Reason("none", "", CLAUDE)

"""Which skills of the dictionary a description asks for, stored once per snapshot.

``extract`` reads a description: it cuts the text into sections by their headings
(``sections``), leaves out what the company offers, takes only the domain from what the
company says about itself, and gives every dictionary entry it finds as a ``Mention``,
with ``required`` or ``nice_to_have`` when the section or the sentence says so. No model
is asked.

``store_pending`` writes the mentions down as ``OpportunitySkill`` rows for every
snapshot that has none yet, or has them from another version of the dictionary, and
adds what the models said: the local one about the technologies it was asked about
(``DescriptionAnalysis.stack``), Claude about what the CV lacks (the ``gaps`` of a
``ClaudeAnalysis``, stored with the latest description of the vacancy).
``JobSnapshot.skills_version`` remembers what a snapshot was read with, so the next run
skips it. ``resolved`` turns the rows of one snapshot into one answer per skill. See
docs/skills.md#mentions.

Usage:
    import job_radar.scoring.skills as scoring_skills
"""

import bisect
import dataclasses
import re
import typing as t

import sqlalchemy as sa
import sqlalchemy.orm as sa_orm

import job_radar.models as models
import job_radar.profile.skills as profile_skills
import job_radar.profile.stack as profile_stack

# Where a mention comes from.
REGEX = "regex"
LOCAL = "local"
CLAUDE = "claude"
# in the order of trust: a later one overrides an earlier one in ``resolved``
SOURCES = (REGEX, LOCAL, CLAUDE)
# What a mention says about the skill; ``None`` is "named, and no more is known".
REQUIRED = "required"
NICE = "nice_to_have"
# asked for as one of several, where the profile has another of them (local model)
ALTERNATIVE = "alternative"
# named, but not asked of the candidate: another team's stack (local model)
NOT_NEEDED = "not_needed"
REQUIREMENTS = (REQUIRED, NICE, ALTERNATIVE, NOT_NEEDED)
# The stronger statement wins when a skill is named more than once.
_STRENGTH = {REQUIRED: 2, NICE: 1, None: 0}

# The kinds of section a description is cut into.
OTHER = "other"
ABOUT = "about"
OFFER = "offer"
# not a kind: what ``_heading`` says of a line that only looks like a heading
MAYBE = "maybe"

_FILLER = (
    r"(?:(?:the|our|your|key|main|minimum|basic|job|role|position|основные|наши|ключевые)\s+)*"
)
# A heading is one of these phrases, alone or with a few words after it.
_PHRASES = {
    NICE: (
        r"nice[\s-]to[\s-]haves?|bonus(?:\s+points)?|preferred(?:\s+\w+)?|good\s+to\s+have|"
        r"pluses|desirable|extra\s+credit|it(?:'s|\s+is|\s+would\s+be)\s+a\s+plus|"
        r"what\s+would\s+be\s+(?:nice|great)|будет\s+плюсом|плюсом\s+будет|желательно|"
        r"будет\s+преимуществом|преимуществом\s+будет"
    ),
    REQUIRED: (
        r"requirements|qualifications|must[\s-]haves?|"
        r"what\s+you(?:'ll|\s+will)?\s+(?:bring|need|have)|"
        r"what\s+we(?:'re|\s+are)\s+looking\s+for|what\s+we\s+expect|we\s+expect|"
        r"who\s+you\s+are|about\s+you|you\s+(?:have|bring)|what\s+it\s+takes|"
        r"your\s+(?:profile|background|skills|experience|qualifications)|"
        r"(?:required|core|technical|hard)\s+(?:skills|qualifications|experience)|"
        r"skills\s+(?:and|&)\s+experience|you(?:'ll|\s+will)\s+need|"
        r"требования|что\s+мы\s+ожидаем|мы\s+ожидаем|ожидания|от\s+вас|нам\s+важно|"
        r"что\s+нужно|мы\s+жд[её]м|ты\s+нам\s+подходишь|вы\s+нам\s+подходите"
    ),
    ABOUT: (
        r"about\s+(?!you\b|your\b|this\b|the\s+(?:role|job|position|opportunity|project)\b)\w+|"
        r"who\s+we\s+are|what\s+we\s+do|our\s+(?:mission|story|values|culture|company|vision)|"
        r"company\s+(?:overview|description|profile)|"
        # "about the company", "about us" in Russian: the linter takes a lone Cyrillic
        # letter for a Latin one, so it is written as an escape
        r"\u043e\s+компании|\u043e\s+нас|кто\s+мы"
    ),
    OFFER: (
        r"benefits|perks|what\s+we\s+offer|we\s+offer|our\s+offer|"
        r"why\s+(?:join|work\s+with|work\s+at|you(?:'ll|\s+will)\s+love)|"
        r"what\s+you(?:'ll|\s+will)\s+get|what(?:'s|\s+is)\s+in\s+it\s+for\s+you|"
        r"equal\s+opportunit\w+|how\s+to\s+apply|"
        r"(?:hiring|interview|recruitment|application)\s+process|"
        r"мы\s+предлагаем|что\s+мы\s+предлагаем|этапы\s+(?:отбора|интервью|собеседован\w+)|"
        r"как\s+откликнуться"
    ),
}
# These are headings only when they stand alone: "Experience with Kafka" is a list item.
_WORDS = {
    REQUIRED: r"experience|skills|requirement",
    OFFER: r"compensation|salary|diversity|условия|бонусы|плюшки|контакты",
}
_HEADINGS = [
    (
        kind,
        re.compile(
            rf"{_FILLER}(?:(?:{phrases})(?:\s+.{{0,25}})?"
            + (rf"|(?:{_WORDS[kind]})" if kind in _WORDS else "")
            + ")",
            re.IGNORECASE,
        ),
    )
    for kind, phrases in _PHRASES.items()
]
# bullets, dashes and "1." / "1)" that start a list item
_BULLET = re.compile("^\\s*(?:[\u2022\\-*\u00b7\u25aa\u25cf\u25e6\u2013\u2014]|\\d+[.)])\\s+")
# What parts a heading from the text on its line: "Nice to have: Kafka", and the bullet of
# a list that lost its line break ("Core skills\u2022 Python").
_INLINE = re.compile("[:\u2022]")
_EDGES = re.compile(r"^[\W_]+|[\W_]+$")
# A sentence ends at ".", "!", "?", ";" followed by a space (not "3.10"), or a line break.
_SENTENCE_END = re.compile(r"[.!?;](?=\s|$)|\n")
_MUST = re.compile(
    r"\b(?:is|are)\s+required\b|\bmust\b|\bmandatory\b|\bessential\b|"
    r"обязательн\w+|необходим\w+|требуется",
    re.IGNORECASE,
)
# How many snapshots ``store_pending`` reads between two commits.
BATCH = 200
# A heading is a short line.
HEADING_MAX = 70
HEADING_WORDS = 8


@dataclasses.dataclass(frozen=True)
class Section:
    """A run of a description under one heading: where it starts and ends in the text
    and what kind it is."""

    start: int
    end: int
    kind: str


@dataclasses.dataclass(frozen=True)
class Mention:
    """A dictionary entry a description names, and what is known about the need."""

    skill: str
    requirement: str | None = None
    source: str = REGEX


def _heading(line: str, following: str) -> tuple[str | None, int]:
    """Whether a line is a heading: its kind (``None``: not a heading, ``MAYBE``: it
    looks like one), and for an inline heading ("Nice to have: Kafka") where the text
    after it starts in the line, otherwise 0."""
    text = line.strip()
    if not text or _BULLET.match(line):
        return None, 0
    split = _INLINE.search(text)
    head, tail = (text[: split.start()], text[split.end() :]) if split else (text, "")
    inline = bool(tail.strip())
    # the typographic apostrophe of "What you\u2019ll bring" is written as the plain one
    name = _EDGES.sub("", head).replace("\u2019", "'")
    words = name.split()
    if not name or len(name) > HEADING_MAX or len(words) > HEADING_WORDS:
        return None, 0
    for kind, pattern in _HEADINGS:
        if pattern.fullmatch(name):
            return kind, (_INLINE.search(line).end() if inline else 0)
    if inline or text[-1] in ".,;!" or not following.strip():
        return None, 0
    titled = sum(word[:1].isupper() for word in words) >= max(2, len(words) * 0.6)
    if split or (len(words) >= 2 and titled):
        return OTHER, 0
    # A short line right above a list or a paragraph.
    above = bool(_BULLET.match(following)) or len(following.strip()) > HEADING_MAX
    return (MAYBE if above else None), 0


def sections(text: str) -> list[Section]:
    """The description cut by its headings. Text before the first heading, and under a
    heading that is none of the known kinds, is ``OTHER``. An inline heading covers its
    own line and the list right under it."""
    found: list[Section] = []
    kind, start, position, inline = OTHER, 0, 0, False
    lines = text.split("\n")
    following = ""
    after = []
    for line in reversed(lines):
        after.append(following)
        following = line if line.strip() else following
    after.reverse()
    for line, following in zip(lines, after, strict=True):
        new, offset = _heading(line, following)
        if new == MAYBE:
            # Enough to end what the company says about itself: the role comes next, and
            # a wrong guess only lets more text be read. Not enough to end what it offers,
            # where short lines are the benefits themselves.
            new = OTHER if kind == ABOUT else None
        if new is None and inline and line.strip() and not _BULLET.match(line):
            new = OTHER
        if new is not None:
            if position > start:
                found.append(Section(start, position, kind))
            kind, start, inline = new, position + offset, bool(offset)
        position += len(line) + 1
    if len(text) > start:
        found.append(Section(start, len(text), kind))
    return found


def _sentence(text: str, ends: list[int], start: int, end: int) -> str:
    """The sentence around text[start:end], given where every sentence of the text ends."""
    n = bisect.bisect_right(ends, start)
    stop = bisect.bisect_left(ends, end)
    return text[ends[n - 1] if n else 0 : ends[stop] if stop < len(ends) else len(text)]


def _requirement(kind: str, sentence: str) -> str | None:
    """What a mention says about the need: its sentence where that is clear ("X is a
    plus", "X is required"), its section otherwise. A sentence that says both of two
    things ("X is required, Y is a plus") is not taken apart: it says nothing."""
    optional = profile_stack.says_optional(sentence)
    must = bool(_MUST.search(sentence))
    if optional and not must and kind != NICE:
        return NICE
    if kind in (REQUIRED, NICE):
        return kind
    return REQUIRED if must and not optional else None


def extract(text: str) -> list[Mention]:
    """The dictionary entries the description names, in the order of the dictionary.
    What the company offers is not read, and what it says about itself gives only its
    domain. A skill named more than once keeps the strongest statement."""
    parts = sections(text)
    starts = [part.start for part in parts]
    ends = [match.end() for match in _SENTENCE_END.finditer(text)]
    lowered = text.lower()
    mentions = []
    for skill in profile_skills.DICTIONARY:
        if not skill.possible(lowered):
            continue
        best: str | None = None
        named = False
        for match in skill.regex.finditer(text):
            part = parts[max(0, bisect.bisect_right(starts, match.start()) - 1)]
            if part.kind == OFFER or (part.kind == ABOUT and skill.category != "domain"):
                continue
            named = True
            kind = OTHER if part.kind == ABOUT else part.kind
            found = _requirement(kind, _sentence(text, ends, match.start(), match.end()))
            if _STRENGTH[found] > _STRENGTH[best]:
                best = found
        if named:
            mentions.append(Mention(skill.name, best))
    return mentions


def local_mentions(analysis: models.DescriptionAnalysis | None) -> list[Mention]:
    """What the local model said about the technologies it was asked about, for the ones
    the dictionary knows."""
    found = []
    for item in (analysis.stack if analysis is not None else None) or []:
        skill = profile_skills.by_name(str(item.get("skill") or ""))
        status = item.get("status")
        if skill is not None and status in REQUIREMENTS:
            found.append(Mention(skill.name, status, LOCAL))
    return found


_CLAUDE_REQUIREMENT = {"must_have": REQUIRED, "nice_to_have": NICE}


def claude_mentions(result: dict[str, t.Any] | None) -> list[Mention]:
    """The gaps of a Claude analysis that name entries of the dictionary: Claude lists
    what the vacancy asks for and the CV lacks, as a must-have or a nice-to-have. A gap
    can name several entries ("Kafka or RabbitMQ"); an entry named by several gaps keeps
    the strongest statement."""
    found: dict[str, str | None] = {}
    for gap in (result or {}).get("gaps") or []:
        if not isinstance(gap, dict):
            continue
        requirement = _CLAUDE_REQUIREMENT.get(gap.get("requirement"))
        for skill in profile_skills.mentioned(str(gap.get("skill") or "")):
            if skill.name not in found or _STRENGTH[requirement] > _STRENGTH[found[skill.name]]:
                found[skill.name] = requirement
    return [Mention(name, requirement, CLAUDE) for name, requirement in found.items()]


def version(local: bool = False, claude: int | None = None) -> str:
    """What the stored mentions of a snapshot depend on: the dictionary, whether the
    local model has answered about the stack, and which Claude analysis is among them.
    A snapshot whose ``skills_version`` differs is read again."""
    return (
        profile_skills.VERSION
        + ("+local" if local else "")
        + (f"+claude{claude}" if claude is not None else "")
    )


def store(
    session: sa_orm.Session,
    snapshot: models.JobSnapshot,
    opportunity_id: int,
    analysis: models.DescriptionAnalysis | None = None,
    claude: models.ClaudeAnalysis | None = None,
) -> int:
    """Replace the stored mentions of one snapshot with what it says now, with the
    local model's answer about it and, for the latest description of a vacancy, with
    Claude's. Returns how many were stored; the caller commits."""
    session.execute(
        sa.delete(models.OpportunitySkill).where(models.OpportunitySkill.snapshot_id == snapshot.id)
    )
    mentions = (
        extract(snapshot.raw_text)
        + local_mentions(analysis)
        + claude_mentions(claude.result if claude is not None else None)
    )
    session.add_all(
        models.OpportunitySkill(
            snapshot_id=snapshot.id,
            opportunity_id=opportunity_id,
            skill=mention.skill,
            requirement=mention.requirement,
            source=mention.source,
        )
        for mention in mentions
    )
    snapshot.skills_version = version(
        analysis is not None and analysis.stack is not None,
        claude.id if claude is not None else None,
    )
    return len(mentions)


@dataclasses.dataclass
class Stats:
    """What one run stored: the snapshots it read and the mentions it found, and how
    many snapshots it left for the next run."""

    snapshots: int = 0
    mentions: int = 0
    left: int = 0


def pending(session: sa_orm.Session) -> list[tuple[int, int, int | None]]:
    """(snapshot id, opportunity id, id of the Claude analysis to store with it) of the
    snapshots whose mentions are missing or out of date: stored with another dictionary,
    before the local model answered, or before Claude did. Newest first: a run with a
    limit then covers the vacancies of the current period."""
    answered = {
        snapshot_id
        for snapshot_id, stack in session.execute(
            sa.select(models.DescriptionAnalysis.snapshot_id, models.DescriptionAnalysis.stack)
        )
        if stack is not None
    }
    # Claude analyses a vacancy, not a snapshot: its answer goes with the latest one.
    claude = dict(
        session.execute(
            sa.select(models.ClaudeAnalysis.opportunity_id, sa.func.max(models.ClaudeAnalysis.id))
            .where(models.ClaudeAnalysis.state == "done")
            .group_by(models.ClaudeAnalysis.opportunity_id)
        ).all()
    )
    rows = session.execute(
        sa.select(
            models.JobSnapshot.id,
            models.SourceRecord.opportunity_id,
            models.JobSnapshot.skills_version,
        )
        .join(models.SourceRecord, models.SourceRecord.id == models.JobSnapshot.source_record_id)
        .order_by(models.JobSnapshot.id.desc())
    ).all()
    due = []
    seen: set[int] = set()
    for snapshot_id, opportunity_id, stored in rows:
        analysis_id = claude.get(opportunity_id) if opportunity_id not in seen else None
        seen.add(opportunity_id)
        if stored != version(snapshot_id in answered, analysis_id):
            due.append((snapshot_id, opportunity_id, analysis_id))
    return due


def store_pending(
    session: sa_orm.Session, *, limit: int | None = None, everything: bool = False
) -> Stats:
    """Store the mentions of every snapshot that needs it (of every snapshot with
    ``everything``), at most ``limit``. Commits in batches, so a long first run can be
    stopped and goes on where it was."""
    if everything:
        session.execute(sa.update(models.JobSnapshot).values(skills_version=None))
        session.commit()
    todo = pending(session)
    stats = Stats(left=max(0, len(todo) - limit) if limit is not None else 0)
    for n, (snapshot_id, opportunity_id, claude_id) in enumerate(todo[:limit], start=1):
        snapshot = session.get(models.JobSnapshot, snapshot_id)
        analysis = session.scalar(
            sa.select(models.DescriptionAnalysis).where(
                models.DescriptionAnalysis.snapshot_id == snapshot_id
            )
        )
        claude = session.get(models.ClaudeAnalysis, claude_id) if claude_id is not None else None
        stats.mentions += store(session, snapshot, opportunity_id, analysis, claude)
        stats.snapshots += 1
        if n % BATCH == 0:
            session.commit()
    session.commit()
    return stats


def resolved(rows: list[models.OpportunitySkill]) -> dict[str, str | None]:
    """One answer per skill from the rows of one snapshot: Claude's where it named the
    skill, the local model's where it was asked, what the text says otherwise."""
    found: dict[str, str | None] = {}
    for row in sorted(rows, key=lambda row: SOURCES.index(row.source)):
        found[row.skill] = row.requirement
    return found

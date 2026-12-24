"""The dictionary of skills: every technology, practice, soft skill and domain a vacancy
can ask for, read from ``skills.yaml`` next to this module.

A ``Skill`` has a canonical name, a pattern that finds it in a text (built from the name
and its aliases unless the file gives one), a category of ``CATEGORIES``, an optional
parent (FastAPI -> Python) and the ``gap`` mark of the entries the stack check asks
about. ``DICTIONARY`` is the whole file in its order, ``by_name`` finds an entry by its
name or alias, ``mentioned`` lists the entries a text mentions, ``VERSION`` changes with
every edit of the file. ``load`` refuses a file with a duplicate name, an unknown
category or parent, or a pattern that does not compile, so a bad edit fails the tests
and not a sync.

Looking for three hundred patterns in a description is slow, so every entry also has
``anchors``: plain pieces of text read from its pattern, one of which a matching text
must contain. ``Skill.possible`` checks them first.

The dictionary describes the market; what the user knows is the profile
(``profile.stack``), whose catalogue is the ``gap`` entries of this one. See
docs/skills.md#the-dictionary.

Usage:
    import job_radar.profile.skills as profile_skills
"""

import collections.abc as cabc
import dataclasses
import functools
import hashlib
import pathlib
import re
import re._constants as re_constants
import re._parser as re_parser
import typing as t

import yaml

PATH = pathlib.Path(__file__).with_name("skills.yaml")

# key in the file -> label, in the order the file and the pages list them
CATEGORIES = {
    "language": "Languages",
    "framework": "Frameworks and libraries",
    "database": "Databases",
    "messaging": "Messaging",
    "api": "APIs and protocols",
    "cloud": "Cloud",
    "devops": "DevOps and tools",
    "data": "Data",
    "ai_ml": "AI / ML",
    "testing": "Testing",
    "practice": "Practices",
    "soft_skill": "Soft skills",
    "domain": "Domains",
}
# The categories that are not technologies: counted apart, so "communication" never
# stands next to "Kafka" in the demand for technologies.
NOT_TECHNOLOGY = frozenset({"practice", "soft_skill", "domain"})
_FIELDS = {"name", "aliases", "pattern", "case", "what", "parent", "gap"}


class DictionaryError(ValueError):
    """The dictionary file has an entry that cannot be used; the message says which."""


@dataclasses.dataclass(frozen=True)
class Skill:
    """One entry of the dictionary: what it is called, how it is found in a text and
    where it belongs."""

    name: str
    category: str
    # regex; case-insensitive unless ``case`` is set
    pattern: str
    case: bool = False
    # how a model is told what is meant
    what: str = ""
    aliases: tuple[str, ...] = ()
    parent: str | None = None
    # the stack check asks about it when the profile lacks it
    gap: bool = False

    @functools.cached_property
    def regex(self) -> re.Pattern[str]:
        return re.compile(self.pattern, 0 if self.case else re.IGNORECASE)

    @functools.cached_property
    def anchors(self) -> frozenset[str] | None:
        """Lower-case pieces one of which every text the pattern matches contains;
        ``None`` when the pattern does not tell."""
        return anchors(self.pattern)

    def possible(self, lowered: str) -> bool:
        """Whether a text, given in lower case, can match at all. A plain look for the
        anchors: tens of times cheaper than the pattern, and most entries are not in
        most texts."""
        return self.anchors is None or any(anchor in lowered for anchor in self.anchors)

    def search(self, text: str) -> re.Match[str] | None:
        return self.regex.search(text)

    @property
    def technology(self) -> bool:
        return self.category not in NOT_TECHNOLOGY


def word_pattern(*names: str) -> str:
    """The pattern of names matched as whole words: not inside a longer word, a dotted
    name or "C++" / "C#"."""
    words = [re.escape(name).replace(r"\ ", r"\s+") for name in names]
    body = words[0] if len(words) == 1 else f"(?:{'|'.join(words)})"
    return rf"(?<![\w.]){body}(?![\w#+])"


# An anchor shorter than this is in nearly every text and saves nothing.
ANCHOR_MIN = 2


def _needed(items: cabc.Iterable[tuple[t.Any, t.Any]]) -> frozenset[str] | None:
    """The anchors of a parsed sequence: of its parts that must be there (a run of
    literal characters, a group, an alternation whose every branch has anchors), the one
    whose shortest piece is the longest."""
    found: list[frozenset[str]] = []
    run = ""
    for op, value in [*items, (None, None)]:
        if op is re_constants.LITERAL:
            run += chr(value).lower()
            continue
        if run:
            found.append(frozenset({run}))
            run = ""
        inner: frozenset[str] | None = None
        if op is re_constants.SUBPATTERN:
            inner = _needed(value[3])
        elif op in (re_constants.MAX_REPEAT, re_constants.MIN_REPEAT) and value[0] >= 1:
            inner = _needed(value[2])
        elif op is re_constants.BRANCH:
            branches = [_needed(branch) for branch in value[1]]
            if all(branch is not None for branch in branches):
                inner = frozenset().union(*branches)
        if inner:
            found.append(inner)
    best = max(found, key=lambda pieces: min(map(len, pieces)), default=None)
    return best if best and min(map(len, best)) >= ANCHOR_MIN else None


def anchors(pattern: str) -> frozenset[str] | None:
    """Lower-case pieces one of which is in every text the pattern matches, read from
    the pattern itself; ``None`` when it has no such piece. Only what must be matched
    counts: lookarounds, optional parts and character classes give nothing."""
    try:
        return _needed(re_parser.parse(pattern))
    except (re.error, AttributeError, TypeError, IndexError, ValueError):
        return None


def _skill(category: str, raw: t.Any) -> Skill:
    entry = {"name": raw} if isinstance(raw, str) else raw
    if not isinstance(entry, dict) or not str(entry.get("name") or "").strip():
        raise DictionaryError(f"{category}: an entry needs a name, got {raw!r}")
    name = str(entry["name"]).strip()
    unknown = set(entry) - _FIELDS
    if unknown:
        raise DictionaryError(f"{name}: unknown field {sorted(unknown)[0]!r}")
    aliases = tuple(str(alias).strip() for alias in entry.get("aliases") or [])
    pattern = entry.get("pattern") or word_pattern(name, *aliases)
    skill = Skill(
        name=name,
        category=category,
        pattern=str(pattern),
        case=bool(entry.get("case", False)),
        what=str(entry.get("what") or name),
        aliases=aliases,
        parent=str(entry["parent"]).strip() if entry.get("parent") else None,
        gap=bool(entry.get("gap", False)),
    )
    try:
        _ = skill.regex
    except re.error as e:
        raise DictionaryError(f"{name}: the pattern does not compile: {e}") from e
    return skill


def load(path: pathlib.Path = PATH) -> list[Skill]:
    """The entries of a dictionary file, in its order. Raises ``DictionaryError`` for an
    entry that cannot be used."""
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    skills: list[Skill] = []
    for category, entries in data.items():
        if category not in CATEGORIES:
            raise DictionaryError(f"unknown category {category!r}")
        skills += [_skill(category, raw) for raw in entries or []]
    names: dict[str, str] = {}
    for skill in skills:
        for name in (skill.name, *skill.aliases):
            if name.lower() in names:
                raise DictionaryError(f"{name!r} is in the dictionary twice")
            names[name.lower()] = skill.name
    for skill in skills:
        if skill.parent is not None and names.get(skill.parent.lower()) != skill.parent:
            raise DictionaryError(f"{skill.name}: unknown parent {skill.parent!r}")
    return skills


DICTIONARY: list[Skill] = load()
# Changes with every edit of the file: what was read with another version is read again.
VERSION = hashlib.sha256(PATH.read_bytes()).hexdigest()[:12]
_BY_NAME = {name.lower(): skill for skill in DICTIONARY for name in (skill.name, *skill.aliases)}


def by_name(name: str) -> Skill | None:
    """The entry with this name or alias, in any case."""
    return _BY_NAME.get(name.strip().lower())


def mentioned(text: str, skills: list[Skill] | None = None) -> list[Skill]:
    """The entries the text mentions, in the order of their first mention."""
    lowered = text.lower()
    found = [
        (match.start(), n, skill)
        for n, skill in enumerate(DICTIONARY if skills is None else skills)
        if skill.possible(lowered) and (match := skill.search(text))
    ]
    return [skill for _, _, skill in sorted(found, key=lambda item: item[:2])]

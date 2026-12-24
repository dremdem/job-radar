"""What a vacancy title says: the role, the seniority and the main language.

The rules are data, in ``titles.yaml`` next to this module. ``parse`` reads a title into a
``Title``: the role is one of ``ROLES`` or ``OTHER`` when no rule matches (those titles
are listed on the page, so a rule can be added), the seniority one of ``LEVELS`` or
``None`` when the title does not say, the language the first one of the skills dictionary
the title names, also through a framework (Django -> Python).

A title is a role phrase with a tail: "Senior Software Engineer, AI Platform (Remote)".
``role`` reads the phrase before the tail first, so the stack and the team in the tail do
not outvote the role, and falls back to the tail only when the phrase says nothing more
than "engineer". ``load`` refuses a file with an unknown role, strength or field, or a
pattern that does not compile. See docs/analytics.md#titles.

Usage:
    import job_radar.profile.titles as profile_titles
"""

import dataclasses
import functools
import pathlib
import re
import typing as t

import yaml

import job_radar.profile.skills as profile_skills

PATH = pathlib.Path(__file__).with_name("titles.yaml")
# The role of a title no rule matches.
OTHER = "other"
OTHER_LABEL = "Other"
# When a rule is asked, in this order (docs/analytics.md#titles).
STRONG, NORMAL, WEAK, GENERIC = "strong", "normal", "weak", "generic"
STRENGTHS = (STRONG, NORMAL, WEAK, GENERIC)
# Where the role phrase of a title ends and its tail begins: a bracket, a comma, a colon,
# a dash or a bar with spaces around it.
_TAIL = re.compile("[(\\[,:]|\\s[-\u2013\u2014|@]\\s")


class TitleRulesError(ValueError):
    """The rules file has an entry that cannot be used; the message names it."""


@dataclasses.dataclass(frozen=True)
class Rule:
    """One way to recognise a role or a seniority in a title."""

    key: str
    pattern: str
    strength: str = NORMAL

    @functools.cached_property
    def regex(self) -> re.Pattern[str]:
        return re.compile(self.pattern, re.IGNORECASE)


@dataclasses.dataclass(frozen=True)
class Rules:
    """The whole rules file: role labels, role rules by strength, seniority levels from
    the lowest to the highest, and the languages that are never a main one."""

    roles: dict[str, str]
    rules: tuple[Rule, ...]
    levels: dict[str, str]
    seniority: tuple[Rule, ...]
    not_main: frozenset[str]

    def of(self, strength: str) -> list[Rule]:
        return [rule for rule in self.rules if rule.strength == strength]


@dataclasses.dataclass(frozen=True)
class Title:
    """A title as the rules read it."""

    role: str
    seniority: str | None = None
    language: str | None = None


def _rule(raw: t.Any, key_field: str, fields: set[str], known: t.Container[str] | None) -> Rule:
    if not isinstance(raw, dict) or not raw.get(key_field) or not raw.get("pattern"):
        raise TitleRulesError(f"a rule needs {key_field!r} and 'pattern', got {raw!r}")
    key = str(raw[key_field])
    unknown = set(raw) - fields
    if unknown:
        raise TitleRulesError(f"{key}: unknown field {sorted(unknown)[0]!r}")
    if known is not None and key not in known:
        raise TitleRulesError(f"{key}: not one of the roles")
    strength = str(raw.get("strength") or NORMAL)
    if strength not in STRENGTHS:
        raise TitleRulesError(f"{key}: unknown strength {strength!r}")
    rule = Rule(key, str(raw["pattern"]), strength)
    try:
        _ = rule.regex
    except re.error as e:
        raise TitleRulesError(f"{key}: the pattern does not compile: {e}") from e
    return rule


def load(path: pathlib.Path = PATH) -> Rules:
    """The rules of a file. Raises ``TitleRulesError`` for an entry that cannot be used."""
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    roles = {str(key): str(label) for key, label in (data.get("roles") or {}).items()}
    if OTHER in roles:
        raise TitleRulesError(f"{OTHER!r} is the role of unmatched titles, not a rule's")
    rules = tuple(
        _rule(raw, "role", {"role", "pattern", "strength"}, roles)
        for raw in data.get("rules") or []
    )
    without = set(roles) - {rule.key for rule in rules}
    if without:
        raise TitleRulesError(f"{sorted(without)[0]}: a role without a rule")
    levels: dict[str, str] = {}
    seniority = []
    for raw in data.get("seniority") or []:
        rule = _rule(raw, "key", {"key", "label", "pattern"}, None)
        if rule.key in levels:
            raise TitleRulesError(f"{rule.key}: the seniority is listed twice")
        levels[rule.key] = str(raw.get("label") or rule.key)
        seniority.append(rule)
    return Rules(
        roles, rules, levels, tuple(seniority), frozenset(data.get("not_a_main_language") or [])
    )


RULES = load()
# key -> label, in the order the pages list them
ROLES: dict[str, str] = RULES.roles | {OTHER: OTHER_LABEL}
LEVELS: dict[str, str] = RULES.levels


def _first(rules: list[Rule], text: str) -> str | None:
    return next((rule.key for rule in rules if rule.regex.search(text)), None)


def _earliest(rules: list[Rule], text: str) -> str | None:
    """The rule that matches first in the text; of two at one place, the one listed first."""
    found = [
        (match.start(), n) for n, rule in enumerate(rules) if (match := rule.regex.search(text))
    ]
    return rules[min(found)[1]].key if found else None


def role(title: str, rules: Rules = RULES) -> str:
    """The role a title names, or ``OTHER``."""
    head = _TAIL.split(title, maxsplit=1)[0]
    return (
        _first(rules.of(STRONG), title)
        or _earliest(rules.of(NORMAL), head)
        or _first(rules.of(WEAK), head)
        or _earliest(rules.of(NORMAL), title)
        or _first(rules.of(WEAK), title)
        or _first(rules.of(GENERIC), title)
        or OTHER
    )


def seniority(title: str, rules: Rules = RULES) -> str | None:
    """The highest seniority a title names, or ``None`` when it names none."""
    named = [rule.key for rule in rules.seniority if rule.regex.search(title)]
    return named[-1] if named else None


def language(title: str, rules: Rules = RULES) -> str | None:
    """The first programming language a title names, also through a framework of the
    skills dictionary (Django -> Python); ``None`` when it names none."""
    for skill in profile_skills.mentioned(title):
        entry: profile_skills.Skill | None = skill
        while entry is not None and entry.category != "language" and entry.parent:
            entry = profile_skills.by_name(entry.parent)
        if entry is not None and entry.category == "language" and entry.name not in rules.not_main:
            return entry.name
    return None


@functools.lru_cache(maxsize=65536)
def _parsed(text: str) -> Title:
    return Title(role(text), seniority(text), language(text))


def parse(title: str | None, rules: Rules | None = None) -> Title:
    """A title read into role, seniority and main language. With the rules of the package
    the answer is remembered: the same titles come again with every period counted."""
    text = " ".join(str(title or "").split())
    if rules is None:
        return _parsed(text)
    return Title(role(text, rules), seniority(text, rules), language(text, rules))

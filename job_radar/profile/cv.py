"""The user's CV, read by code: the Markdown file of ``JOB_RADAR_CV_PATH``.

``load`` reads the file into a ``Cv``: its text, when it was changed and its ``digest``,
the version that tells two texts apart; ``current`` is the CV of the settings. ``check``
runs the rules of the Profile page over a text and returns a ``Finding`` for each: the
length (``words``), the sections (``headings``), and in the experience (``experience``)
the dates (``ranges``), the numbers in the bullets (``bullets``, ``has_number``) and the
words the bullets start with. ``against_profile`` compares the text with the lists of
the profile: what is called known and never named (``names`` looks for a name as the
skills dictionary does), and what the CV names that the stack check would still count
as a gap. No model is asked and nothing is stored: the file is read where it lies. See
docs/cv.md.

Usage:
    import job_radar.profile.cv as profile_cv
"""

import collections
import dataclasses
import datetime as dt
import functools
import hashlib
import pathlib
import re

import job_radar.config as config
import job_radar.profile.skills as profile_skills
import job_radar.profile.stack as profile_stack

# The length that is fine, in words: under it a CV says too little, over it it runs past
# two pages in most layouts.
SHORT = 250
LONG = 900
# The share of the bullets of the experience that need a number, in percent.
NUMBERS_SHARE = 50
# A word that starts this many bullets is a repetition.
REPEATED = 3
# How many bullets a finding lists, and how long a listed one may be.
EXAMPLES = 5
EXAMPLE_LENGTH = 100
# A heading longer than this is a job or a project, whatever words it has.
HEADING_WORDS = 4
# The level of a line of bold text taken as a heading: under every Markdown heading.
BOLD_LEVEL = 7

EXPERIENCE = "experience"
SKILLS = "skills"
EDUCATION = "education"
SUMMARY = "summary"
# The words that give a heading its kind, in the order they are asked.
KINDS = {
    EXPERIENCE: ("experience", "employment", "work history", "career", "опыт"),
    SKILLS: ("skills", "technologies", "stack", "tools", "навыки", "технологии", "стек"),
    EDUCATION: (
        "education",
        "courses",
        "certifications",
        "certificates",
        "образование",
        "курсы",
        "сертификаты",
    ),
    SUMMARY: ("summary", "about", "profile", "objective", "о себе", "обо мне"),  # noqa: RUF001
}
# The sections a CV is expected to have; a summary is only noted.
REQUIRED = (EXPERIENCE, SKILLS, EDUCATION)

_MONTHS = (
    ("jan", "янв"),
    ("feb", "фев"),
    ("mar", "мар"),
    ("apr", "апр"),
    ("may", "ма[йя]"),
    ("jun", "июн"),
    ("jul", "июл"),
    ("aug", "авг"),
    ("sep", "сен"),
    ("oct", "окт"),
    ("nov", "ноя"),
    ("dec", "дек"),
)
_MONTH = "|".join(f"{english}|{russian}" for english, russian in _MONTHS)
_DATE = (
    rf"(?:(?P<word{{n}}>{_MONTH})[^\W\d_]*\.?,?\s+|(?P<number{{n}}>\d{{{{1,2}}}})[/.])?"
    r"(?P<year{n}>(?:19|20)\d{{2}})"
)
_NOW = r"present|now|current|today|ongoing|н\.\s?в\.?|наст\w*\.?\s+время|сейчас"
_RANGE = re.compile(
    rf"(?<![\w/.]){_DATE.format(n=1)}\s*(?:-|\u2013|\u2014|\bto\b)\s*"
    rf"(?:{_DATE.format(n=2)}|(?P<now>{_NOW}))(?![\w/])",
    re.IGNORECASE,
)
_HEADING = re.compile(r"^\s{0,3}(?P<level>#{1,6})\s+(?P<text>.+?)\s*#*\s*$")
_BOLD_LINE = re.compile(r"^\s*(?P<mark>\*\*|__)(?P<text>[^*_].*?)(?P=mark):?\s*$")
_BULLET = re.compile(r"^\s*(?:[-*+]|\u2022)\s+(?P<text>.+?)\s*$")
_LINK = re.compile(r"\]\([^)]*\)|https?://\S+")
_WORD = re.compile(r"\w+(?:[-'\u2019.]\w+)*")
# A digit that does not belong to a name (S3, EC2, k8s), with what may stand around it.
_NUMBER = re.compile(
    r"(?<![\w.])[$\u20ac\u00a3]?(?P<digits>\d[\d.,]*)\s?(?:%|x|k|m|bn|\+)?(?!\w)", re.I
)
_YEAR = re.compile(r"(?:19|20)\d{2}")
_FIRST_WORD = re.compile(r"[^\W\d_]+")


@dataclasses.dataclass(frozen=True)
class Cv:
    """The CV file as it is now: where it lies, its text, when it was changed and the
    version of the text."""

    path: pathlib.Path
    text: str
    # the first 12 characters of the SHA-256 of the file
    digest: str
    modified: dt.datetime


@dataclasses.dataclass(frozen=True)
class Finding:
    """What one rule of the check says about a CV: fine or not, in a sentence, with the
    lines it is about."""

    key: str
    title: str
    ok: bool
    text: str
    examples: tuple[str, ...] = ()


@dataclasses.dataclass(frozen=True)
class Heading:
    """A heading of the CV: the line it is on, its text, the kind of section it opens
    (``None``: a job, a project, the name) and its level, 1 the highest."""

    line: int
    text: str
    kind: str | None
    level: int = 1


@dataclasses.dataclass(frozen=True)
class Range:
    """A date range as the CV writes it. A date is (year, month), the month ``None``
    when only the year is given; ``end`` is ``None`` for "present"."""

    text: str
    start: tuple[int, int | None]
    end: tuple[int, int | None] | None


@dataclasses.dataclass(frozen=True)
class Comparison:
    """The CV against the profile: what the profile calls known and the CV never names,
    and the technologies the CV names with the level the stack check gives them."""

    missing: list[str]
    unlisted: list[tuple[str, str]]


def digest(data: bytes) -> str:
    """The version of a CV text."""
    return hashlib.sha256(data).hexdigest()[:12]


def load(path: pathlib.Path | None) -> Cv | None:
    """The CV at ``path``; ``None`` when no path is set or there is no such file."""
    if path is None:
        return None
    path = path.expanduser()
    if not path.is_file():
        return None
    data = path.read_bytes()
    modified = dt.datetime.fromtimestamp(path.stat().st_mtime, dt.UTC)
    return Cv(path, data.decode("utf-8", errors="replace"), digest(data), modified)


@functools.lru_cache(maxsize=1)
def _path() -> pathlib.Path | None:
    return config.Settings().cv_path


_cache: dict[pathlib.Path, tuple[float, Cv | None]] = {}


def current() -> Cv | None:
    """The CV of the settings, read again only when the file changed; ``None`` without
    one. For code that has no request to take the settings from: an analytics section,
    a sync step."""
    path = _path()
    if path is None:
        return None
    path = path.expanduser()
    mtime = path.stat().st_mtime if path.is_file() else -1.0
    cached = _cache.get(path)
    if cached is None or cached[0] != mtime:
        _cache[path] = (mtime, load(path))
    return _cache[path][1]


def words(text: str) -> int:
    """How many words a text has, without the addresses of its links."""
    return len(_WORD.findall(_LINK.sub("]", text)))


def _kind(text: str) -> str | None:
    if len(_WORD.findall(text)) > HEADING_WORDS or re.search(r"\d", text):
        return None
    lowered = text.casefold()
    for kind, names in KINDS.items():
        if any(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", lowered) for name in names):
            return kind
    return None


def headings(text: str) -> list[Heading]:
    """The headings of a CV in their order: Markdown headings and lines that are nothing
    but bold text."""
    found = []
    for number, line in enumerate(text.splitlines()):
        match = _HEADING.match(line) or _BOLD_LINE.match(line)
        if match:
            title = match["text"].strip(" *_:")
            level = len(match["level"]) if "level" in match.groupdict() else BOLD_LEVEL
            found.append(Heading(number, title, _kind(title), level))
    return found


def experience(text: str) -> str:
    """The lines of the experience: from an experience heading to the next heading of
    another kind, or to a Markdown heading of its own level or above (``## Projects``
    after ``## Experience``; a job under ``###`` does not end it). The whole text when it
    has no experience heading."""
    found = {heading.line: heading for heading in headings(text)}
    if not any(heading.kind == EXPERIENCE for heading in found.values()):
        return text
    # the level of the heading that opened the experience; ``None`` outside it
    opened: int | None = None
    kept = []
    for number, line in enumerate(text.splitlines()):
        heading = found.get(number)
        if heading is None:
            if opened is not None:
                kept.append(line)
        elif heading.kind == EXPERIENCE:
            opened = heading.level
        elif heading.kind is not None or (
            opened is not None and heading.level <= opened and heading.level < BOLD_LEVEL
        ):
            opened = None
        elif opened is not None:
            kept.append(line)
    return "\n".join(kept)


def bullets(text: str) -> list[str]:
    """The list items of the experience, each on one line."""
    found: list[str] = []
    open_item = False
    for line in experience(text).splitlines():
        match = None if _HEADING.match(line) or _BOLD_LINE.match(line) else _BULLET.match(line)
        if match:
            found.append(match["text"])
        elif open_item and line.strip() and line[:1].isspace():
            found[-1] += " " + line.strip()
        open_item = bool(match) or (open_item and bool(line.strip()) and line[:1].isspace())
    return found


def _date(match: re.Match[str], n: int) -> tuple[int, int | None]:
    month = None
    if match[f"word{n}"]:
        word = match[f"word{n}"].casefold()
        month = next(
            number
            for number, names in enumerate(_MONTHS, start=1)
            if any(re.match(name, word) for name in names)
        )
    elif match[f"number{n}"] and 1 <= int(match[f"number{n}"]) <= 12:
        month = int(match[f"number{n}"])
    return int(match[f"year{n}"]), month


def ranges(text: str) -> list[Range]:
    """The date ranges of a CV in their order."""
    return [
        Range(
            re.sub(r"\s+", " ", match[0]),
            _date(match, 1),
            None if match["now"] else _date(match, 2),
        )
        for match in _RANGE.finditer(text)
    ]


def has_number(text: str) -> bool:
    """Whether a bullet has a number: a digit that is not part of a name and not a year."""
    return any(not _YEAR.fullmatch(match["digits"]) for match in _NUMBER.finditer(text))


def _cut(text: str) -> str:
    return text if len(text) <= EXAMPLE_LENGTH else text[: EXAMPLE_LENGTH - 3].rstrip() + "..."


def _length(text: str) -> Finding:
    count = words(text)
    if count < SHORT:
        detail = f"under {SHORT}, too little to match a vacancy against"
    elif count > LONG:
        detail = f"over {LONG}, more than two pages in most layouts"
    else:
        detail = f"within {SHORT} to {LONG}, about one to two pages"
    return Finding("length", "Length", SHORT <= count <= LONG, f"{count} words: {detail}.")


def _sections(text: str) -> Finding:
    found = headings(text)
    if not found:
        detail = "No headings found: the sections are read from Markdown headings."
        return Finding("sections", "Sections", False, detail)
    kinds = {heading.kind for heading in found}
    missing = [kind for kind in REQUIRED if kind not in kinds]
    if missing:
        return Finding("sections", "Sections", False, f"No heading for: {', '.join(missing)}.")
    detail = "Experience, skills and education have their headings."
    if SUMMARY not in kinds:
        detail += " No summary heading."
    return Finding("sections", "Sections", True, detail)


def _dates(text: str) -> Finding:
    found = ranges(experience(text))
    if not found:
        detail = "No date ranges in the experience, like 2021 - 2024 or Mar 2021 - present."
        return Finding("dates", "Dates", False, detail)
    backwards = tuple(
        one.text
        for one in found
        if one.end is not None
        and (one.end[0], one.end[1] or 12) < (one.start[0], one.start[1] or 1)
    )
    if backwards:
        detail = "A range ends before it starts."
        return Finding("dates", "Dates", False, detail, backwards[:EXAMPLES])
    months = sum(1 for one in found if one.start[1] is not None)
    if 0 < months < len(found):
        detail = (
            f"Dates are written in two ways: {months} with a month, "
            f"{len(found) - months} with years only."
        )
        years = tuple(one.text for one in found if one.start[1] is None)
        return Finding("dates", "Dates", False, detail, years[:EXAMPLES])
    noun = "date range" if len(found) == 1 else "date ranges"
    detail = f"{len(found)} {noun} in the experience, written one way."
    return Finding("dates", "Dates", True, detail)


def _numbers(items: list[str]) -> Finding:
    title = "Numbers in bullets"
    if not items:
        return Finding("numbers", title, True, "No bullets found, nothing to check.")
    without = [item for item in items if not has_number(item)]
    counted = len(items) - len(without)
    verb = "has" if counted == 1 else "have"
    detail = f"{counted} of {len(items)} bullets of the experience {verb} a number."
    ok = 100 * counted >= NUMBERS_SHARE * len(items)
    return Finding("numbers", title, ok, detail, tuple(_cut(item) for item in without[:EXAMPLES]))


def _repetition(items: list[str]) -> Finding:
    firsts: collections.Counter[str] = collections.Counter()
    spelled: dict[str, str] = {}
    for item in items:
        match = _FIRST_WORD.match(item)
        if match:
            firsts[match[0].casefold()] += 1
            spelled.setdefault(match[0].casefold(), match[0])
    repeated = [(word, count) for word, count in firsts.most_common() if count >= REPEATED]
    if not repeated:
        detail = f"No word starts {REPEATED} bullets or more."
        return Finding("repetition", "Repetition", True, detail)
    listed = ", ".join(f"{spelled[word]} ({count})" for word, count in repeated)
    return Finding(
        "repetition", "Repetition", False, f"Bullets start with the same word: {listed}."
    )


def check(text: str) -> list[Finding]:
    """What every rule says about a CV text, in the order of the page."""
    items = bullets(text)
    return [_length(text), _sections(text), _dates(text), _numbers(items), _repetition(items)]


def names(text: str, name: str) -> bool:
    """Whether a text names a skill: by the pattern of its dictionary entry, or as a
    whole word in any case when the dictionary does not have it."""
    skill = profile_skills.by_name(name)
    if skill is not None:
        return skill.search(text) is not None
    return re.search(profile_skills.word_pattern(name.strip()), text, re.IGNORECASE) is not None


def against_profile(text: str, profile: profile_stack.Profile) -> Comparison:
    """The CV text against the lists of a profile."""
    missing = [name for name in profile.known if not names(text, name)]
    level = profile_stack.levels(profile)
    unlisted = []
    for skill in profile_skills.mentioned(text):
        found = level.get(skill.name, profile_stack.UNKNOWN)
        costs = skill.gap or found != profile_stack.UNKNOWN
        if skill.technology and costs and found != "known":
            unlisted.append((skill.name, found))
    return Comparison(missing, unlisted)

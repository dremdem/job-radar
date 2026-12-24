"""The user's CVs when there are several: the variants, the default one and the base.

A variant is a Markdown file the user writes: every ``*.md`` of the folder
``JOB_RADAR_CV_DIR`` and the file of ``JOB_RADAR_CV_PATH``, called by its file name
without ``.md``. ``found`` lists them as ``Variant`` objects, read where they lie. What
the files cannot say is in ``Marks``, chosen on the Profile page and stored in
``AppSetting`` (``load_marks``, ``save_marks``): the name of the **default** variant, the
one every reader of "the CV" uses (``default``; ``in_effect`` and ``current`` give its
file to a sync step, an analytics section), the name of the optional **base**, the full
record the others are compared with (``base``), and the **roles** each variant is for,
the roles a vacancy title is read into (``tagged``). ``beyond`` is the comparison with
the base: what a variant says and the base does not. The database holds names, never a
text. Which variant goes with one vacancy is in ``job_radar.review.cv``. See
docs/cv.md#several-cvs and docs/adr/0003-several-cvs.md.

Usage:
    import job_radar.profile.variants as profile_variants
"""

import dataclasses
import functools
import pathlib
import typing as t

import sqlalchemy.orm as sa_orm

import job_radar.config as config
import job_radar.models as models
import job_radar.profile.cv as profile_cv
import job_radar.profile.skills as profile_skills

SETTINGS_KEY = "cv_variants"
# Files of the folder that are not a CV, by their name without the extension.
SKIPPED = frozenset({"readme"})


class Paths(t.NamedTuple):
    """Where the CVs are looked for: the one file and the folder of the settings."""

    cv_path: pathlib.Path | None = None
    cv_dir: pathlib.Path | None = None

    @classmethod
    def of(cls, settings: config.Settings) -> "Paths":
        return cls(settings.cv_path, settings.cv_dir)


@dataclasses.dataclass(frozen=True)
class Variant:
    """One CV of the user: the name it goes by and its file as it is now."""

    name: str
    cv: profile_cv.Cv


@dataclasses.dataclass(frozen=True)
class Marks:
    """What the files cannot say, by the name of a variant: which one is the default,
    which one, if any, is the base (``None``: not chosen), and the roles a variant is
    for, as the keys of ``job_radar.profile.titles``."""

    default: str | None = None
    base: str | None = None
    roles: dict[str, tuple[str, ...]] = dataclasses.field(default_factory=dict)


@dataclasses.dataclass(frozen=True)
class Beyond:
    """What a variant says and the base does not: technologies it names, and date ranges
    of its experience, as the variant writes them."""

    technologies: tuple[str, ...] = ()
    ranges: tuple[str, ...] = ()

    def __bool__(self) -> bool:
        return bool(self.technologies or self.ranges)


@functools.lru_cache(maxsize=1)
def _paths() -> Paths:
    return Paths.of(config.Settings())


def found(paths: Paths | None = None) -> list[Variant]:
    """The variants there are now: the file of ``JOB_RADAR_CV_PATH`` first, then the
    files of the folder by name. A name is taken once: a file of the folder called like
    the first one is left out. ``paths``: the settings of the caller; without them the
    ones of the environment."""
    paths = _paths() if paths is None else paths
    variants: list[Variant] = []
    first = profile_cv.load(paths.cv_path)
    if first is not None:
        variants.append(Variant(first.path.stem, first))
    folder = paths.cv_dir.expanduser() if paths.cv_dir is not None else None
    if folder is not None and folder.is_dir():
        taken = {variant.name.casefold() for variant in variants}
        files = sorted(folder.glob("*.md"), key=lambda path: path.stem.casefold())
        for path in files:
            name = path.stem
            if name.startswith(".") or name.casefold() in SKIPPED | taken:
                continue
            cv = profile_cv.load(path)
            if cv is not None:
                variants.append(Variant(name, cv))
                taken.add(name.casefold())
    return variants


def load_marks(session: sa_orm.Session) -> Marks:
    row = session.get(models.AppSetting, SETTINGS_KEY)
    stored = row.value if row is not None and isinstance(row.value, dict) else {}
    roles = stored.get("roles")
    return Marks(
        stored.get("default") or None,
        stored.get("base") or None,
        {name: tuple(keys) for name, keys in roles.items() if keys}
        if isinstance(roles, dict)
        else {},
    )


def save_marks(session: sa_orm.Session, marks: Marks) -> None:
    row = session.get(models.AppSetting, SETTINGS_KEY) or models.AppSetting(key=SETTINGS_KEY)
    row.value = {
        "default": marks.default,
        "base": marks.base,
        "roles": {name: list(keys) for name, keys in marks.roles.items() if keys},
    }
    session.add(row)
    session.commit()


def named(variants: list[Variant], name: str | None) -> Variant | None:
    """The variant of a name; ``None`` without a name or without such a file."""
    return next((variant for variant in variants if variant.name == name), None)


def default(variants: list[Variant], marks: Marks) -> Variant | None:
    """The variant every reader of "the CV" uses: the marked one, and until one is
    marked (or when its file is gone) the first of ``found``."""
    return named(variants, marks.default) or (variants[0] if variants else None)


def base(variants: list[Variant], marks: Marks) -> Variant | None:
    """The variant marked as the full record; ``None`` when none is, or its file is
    gone."""
    return named(variants, marks.base)


def tagged(variants: list[Variant], marks: Marks, role: str) -> list[Variant]:
    """The variants marked as written for a role, in the order of ``found``."""
    return [variant for variant in variants if role in marks.roles.get(variant.name, ())]


def picked(
    session: sa_orm.Session, name: str | None = None, paths: Paths | None = None
) -> tuple[Variant | None, bool]:
    """The variant a reader asked for by its name, and whether it is the default one.
    Without a name, or with one no file has, the default variant; ``None`` without a
    CV."""
    variants = found(paths)
    fallback = default(variants, load_marks(session))
    chosen = named(variants, name) or fallback
    return chosen, chosen is fallback


def in_effect(session: sa_orm.Session, paths: Paths | None = None) -> profile_cv.Cv | None:
    """The file of the default variant as it is now; ``None`` without a CV."""
    chosen = default(found(paths), load_marks(session))
    return chosen.cv if chosen is not None else None


def current(session: sa_orm.Session, settings: config.Settings) -> profile_cv.Cv | None:
    """``in_effect`` for a caller that has the settings at hand: a route, a sync step."""
    return in_effect(session, Paths.of(settings))


def _agree(one: tuple[int, int | None] | None, other: tuple[int, int | None] | None) -> bool:
    """Whether two dates may be the same one: a date without a month is any month of its
    year, "present" only "present"."""
    if one is None or other is None:
        return one is other
    return one[0] == other[0] and (one[1] is None or other[1] is None or one[1] == other[1])


def beyond(text: str, base_text: str) -> Beyond:
    """What the text of a variant has and the text of the base does not."""
    in_base = {skill.name for skill in profile_skills.mentioned(base_text)}
    technologies = tuple(
        skill.name
        for skill in profile_skills.mentioned(text)
        if skill.technology and skill.name not in in_base
    )
    recorded = profile_cv.ranges(base_text)
    ranges = tuple(
        one.text
        for one in profile_cv.ranges(profile_cv.experience(text))
        if not any(
            _agree(one.start, other.start) and _agree(one.end, other.end) for other in recorded
        )
    )
    return Beyond(technologies, ranges)

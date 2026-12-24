"""Which CV goes with one vacancy, when there are several (docs/cv.md#the-cv-of-a-vacancy).

``suggest`` picks a variant by the role of the title: the one marked for that role on
the Profile page; of several, the one written in the language of the vacancy
(``cyrillic``), then the default one; with none marked, the default. ``choice`` adds
what the user chose on the card (``Opportunity.cv_variant``, set by ``choose``) and
returns a ``Choice``: the variant **in effect**, the suggestion and why. Claude's
analysis reads the variant in effect and stores its name and version on the run;
``made_with`` says which variant a stored run read, and so whether its match is about
the CV the vacancy goes with now. ``record_sent`` remembers the variant in effect on a
vacancy when the user marks it applied, as the CV that went out with the application;
``correct_sent`` is the user's own word on it afterwards. Nothing here starts a run or
sends anything.

Usage:
    import job_radar.review.cv as review_cv
"""

import dataclasses
import re
import typing as t

import sqlalchemy.orm as sa_orm

import job_radar.models as models
import job_radar.profile.titles as profile_titles
import job_radar.profile.variants as profile_variants
import job_radar.scoring.description as scoring_description

# The share of Cyrillic letters from which a text counts as written in Russian.
CYRILLIC_SHARE = 0.3
# How much of a text is read to tell its language.
LANGUAGE_SAMPLE = 4000

_LETTER = re.compile(r"[^\W\d_]")
_CYRILLIC = re.compile(r"[\u0400-\u04ff]")


class Files(t.NamedTuple):
    """What a choice is made from: the variants there are and the marks of the Profile
    page."""

    variants: list[profile_variants.Variant]
    marks: profile_variants.Marks


@dataclasses.dataclass(frozen=True)
class Choice:
    """The CV of one vacancy: the variant in effect (``None`` without a CV), the one
    suggested, and how both came about."""

    variant: profile_variants.Variant | None
    suggested: profile_variants.Variant | None
    # the role the title was read into, and whether a variant is marked for it
    role: str = profile_titles.OTHER
    by_role: bool = False
    # the user chose the variant in effect on the card
    own: bool = False
    # the name the user chose, when its file is gone: the suggestion is in effect
    lost: str | None = None
    # every variant there is, by name, and the default one
    names: tuple[str, ...] = ()
    default: str | None = None

    @property
    def name(self) -> str | None:
        return self.variant.name if self.variant is not None else None


def cyrillic(text: str) -> bool:
    """Whether a text is written mostly in Cyrillic letters."""
    sample = text[:LANGUAGE_SAMPLE]
    letters = len(_LETTER.findall(sample))
    return letters > 0 and len(_CYRILLIC.findall(sample)) >= CYRILLIC_SHARE * letters


def suggest(
    variants: list[profile_variants.Variant],
    marks: profile_variants.Marks,
    title: str | None,
    description: str | None = None,
) -> tuple[profile_variants.Variant | None, str, bool]:
    """The variant suggested for a vacancy, the role its title was read into, and
    whether the suggestion comes from a mark for that role (else it is the default)."""
    role = profile_titles.parse(title).role
    fallback = profile_variants.default(variants, marks)
    marked = profile_variants.tagged(variants, marks, role)
    if not marked:
        return fallback, role, False
    if len(marked) > 1:
        russian = cyrillic(f"{title or ''}\n{description or ''}")
        same = [variant for variant in marked if cyrillic(variant.cv.text) == russian]
        marked = same or marked
    return (fallback if fallback in marked else marked[0]), role, True


def choice(
    opportunity: models.Opportunity,
    variants: list[profile_variants.Variant],
    marks: profile_variants.Marks,
    description: str | None = None,
) -> Choice:
    """The CV of a vacancy among the given variants."""
    suggested, role, by_role = suggest(variants, marks, opportunity.title, description)
    fallback = profile_variants.default(variants, marks)
    own = profile_variants.named(variants, opportunity.cv_variant)
    return Choice(
        variant=own or suggested,
        suggested=suggested,
        role=role,
        by_role=by_role,
        own=own is not None,
        lost=opportunity.cv_variant if opportunity.cv_variant and own is None else None,
        names=tuple(variant.name for variant in variants),
        default=fallback.name if fallback is not None else None,
    )


def session_paths(session: sa_orm.Session) -> profile_variants.Paths | None:
    """Where the CVs are, by the settings a web request carries on its session;
    ``None`` elsewhere: the settings of the environment are used then."""
    settings = session.info.get("settings")
    return profile_variants.Paths.of(settings) if settings is not None else None


def files(session: sa_orm.Session, paths: profile_variants.Paths | None = None) -> Files:
    """The variants and the marks as they are now."""
    paths = paths if paths is not None else session_paths(session)
    return Files(profile_variants.found(paths), profile_variants.load_marks(session))


def of(
    session: sa_orm.Session,
    opportunity: models.Opportunity,
    paths: profile_variants.Paths | None = None,
    known: Files | None = None,
) -> Choice:
    """The CV of a vacancy with the files and the marks as they are now; ``known``
    spares reading them again for every vacancy of a list."""
    variants, marks = known if known is not None else files(session, paths)
    # the description is read only when the language has to decide between variants
    role = profile_titles.parse(opportunity.title).role
    several = len(profile_variants.tagged(variants, marks, role)) > 1
    description = scoring_description.latest_description(opportunity) if several else None
    return choice(opportunity, variants, marks, description)


def choose(session: sa_orm.Session, opportunity: models.Opportunity, name: str | None) -> None:
    """Remember the variant the user chose for a vacancy; without a name, go back to
    the suggestion. No analysis is started: a run costs, the user decides."""
    opportunity.cv_variant = name or None
    session.commit()


def made_with(analysis: models.ClaudeAnalysis | None, default: str | None) -> str | None:
    """The name of the variant a run of Claude read: the stored one, and for a run made
    before there were variants the default one, which is what it read."""
    if analysis is None:
        return None
    return analysis.cv_variant or default


def record_sent(
    session: sa_orm.Session,
    opportunity: models.Opportunity,
    paths: profile_variants.Paths | None = None,
    *,
    version: bool = True,
) -> None:
    """Remember the CV in effect now as the one that went out with the application to a
    vacancy: its name and the version of its file. Called when the user marks the
    vacancy applied; it asks nothing. Without a CV nothing is known and nothing is
    stored. ``version=False`` for an application sent some time ago: the file may have
    changed since, so only the name is kept. Does not commit: the caller does."""
    variant = of(session, opportunity, paths).variant
    opportunity.cv_sent = variant.name if variant is not None else None
    opportunity.cv_sent_version = variant.cv.digest if variant is not None and version else None


def correct_sent(
    session: sa_orm.Session, opportunity: models.Opportunity, name: str | None
) -> None:
    """The user's own word on which CV went out; without a name, unknown. Which version
    of the file it was is not known any more, so none is kept."""
    opportunity.cv_sent = name or None
    opportunity.cv_sent_version = None
    session.commit()

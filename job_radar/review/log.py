"""The log of your recent actions, for the Log page (#92).

``recent`` gathers what you did with vacancies into one list, newest first: decisions
(interested / ignore / applied, an ignore with a reason) from ``models.UserAction``, with
the undone ones marked; applications and rejections; notes and the events you added; your
messages in a vacancy's Claude chat. Decisions made before decisions were logged (#56)
come from the vacancy's own state and ``state_changed_at``. Each ``Entry`` carries the
vacancy, so the page links to it. ``GROUPS`` are the kinds the page can narrow the list
to. The undo itself is ``review/undo.py``; the page is ``GET /log`` in
``web/routes/log.py``. See docs/queue.md#log.

Usage:
    import job_radar.review.log as review_log
"""

import dataclasses
import datetime as dt

import sqlalchemy as sa
import sqlalchemy.orm as sa_orm

import job_radar.models as models
import job_radar.review.notes as review_notes
import job_radar.review.undo as review_undo

# The kinds the page can narrow the list to: key -> label.
GROUPS = {
    "decisions": "Decisions",
    "applications": "Applications",
    "notes": "Notes & events",
    "chat": "Chat",
}
DEFAULT_LIMIT = 300
# States you set by hand; "new" and "auto-ignore" are the app's.
_MANUAL_STATES = (
    models.OpportunityState.INTERESTED,
    models.OpportunityState.IGNORE,
    models.OpportunityState.APPLIED,
)


@dataclasses.dataclass(frozen=True)
class Entry:
    """One line of the log: when, what, of which kind, and the vacancy it was about
    (None for a company-wide record such as a rejection from mail)."""

    at: dt.datetime
    group: str
    what: str
    opportunity: models.Opportunity | None
    company: str
    detail: str = ""
    undone: bool = False


@dataclasses.dataclass(frozen=True)
class _Raw:
    """An entry before its vacancy is loaded."""

    at: dt.datetime
    group: str
    what: str
    opportunity_id: int | None
    company_id: int | None = None
    detail: str = ""
    undone: bool = False


def _utc(value: dt.datetime) -> dt.datetime:
    return value if value.tzinfo else value.replace(tzinfo=dt.UTC)


def _short(text: str | None, size: int = 80) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= size else text[: size - 1] + "\u2026"


def _decisions(session: sa_orm.Session) -> list[_Raw]:
    found = []
    reason_notes = set()
    logged = set()
    for action in session.scalars(sa.select(models.UserAction)):
        logged.add(action.opportunity_id)
        what = review_undo.STATE_LABELS[action.to_state]
        note = session.get(models.OpportunityNote, action.note_id) if action.note_id else None
        if note is not None:
            reason_notes.add(note.id)
            what = f"ignore ({review_notes.describe(note)})"
        found.append(
            _Raw(
                _utc(action.created_at),
                "decisions",
                what,
                action.opportunity_id,
                undone=action.undone_at is not None,
            )
        )
    with_applications = set(
        session.scalars(
            sa.select(models.Application.opportunity_id).where(
                models.Application.opportunity_id.is_not(None)
            )
        )
    )
    # Before the log (#56) only the vacancy remembers your last decision.
    for oid, state, at in session.execute(
        sa.select(
            models.Opportunity.id, models.Opportunity.state, models.Opportunity.state_changed_at
        ).where(
            models.Opportunity.state.in_(_MANUAL_STATES),
            models.Opportunity.state_changed_at.is_not(None),
        )
    ):
        applied_twice = state is models.OpportunityState.APPLIED and oid in with_applications
        if oid not in logged and not applied_twice:
            found.append(_Raw(_utc(at), "decisions", review_undo.STATE_LABELS[state], oid))
    for note in session.scalars(sa.select(models.OpportunityNote)):
        # an ignore reason is part of its decision above
        if note.id in reason_notes:
            continue
        is_note = note.kind is models.NoteKind.NOTE
        what = "note" if is_note else f"ignore ({review_notes.describe(note)})"
        detail = _short(note.comment) if is_note else ""
        group = "notes" if is_note else "decisions"
        found.append(_Raw(_utc(note.created_at), group, what, note.opportunity_id, detail=detail))
    return found


def _records(session: sa_orm.Session) -> list[_Raw]:
    found = []
    for a in session.scalars(
        sa.select(models.Application).where(
            models.Application.review != models.ApplicationReview.DISMISSED
        )
    ):
        detail = "" if a.source is models.ApplicationSource.MANUAL else f"from {a.source.value}"
        found.append(
            _Raw(
                _utc(a.applied_at),
                "applications",
                "applied",
                a.opportunity_id,
                a.company_id,
                detail,
            )
        )
    for r in session.scalars(sa.select(models.Rejection)):
        detail = "" if r.source is models.RejectionSource.MANUAL else f"from {r.source.value}"
        found.append(
            _Raw(
                _utc(r.rejected_at),
                "applications",
                "rejected",
                r.opportunity_id,
                r.company_id,
                detail,
            )
        )
    for e in session.scalars(
        sa.select(models.CompanyEvent).where(
            models.CompanyEvent.kind.not_in(models.FILL_EVENT_KINDS)
        )
    ):
        what = e.kind.replace("_", " ")
        found.append(
            _Raw(_utc(e.at), "notes", what, e.opportunity_id, e.company_id, _short(e.comment))
        )
    for m in session.scalars(
        sa.select(models.ClaudeMessage).where(models.ClaudeMessage.role == "user")
    ):
        found.append(
            _Raw(_utc(m.created_at), "chat", "chat", m.opportunity_id, detail=_short(m.text))
        )
    return found


def recent(session: sa_orm.Session, group: str = "", limit: int = DEFAULT_LIMIT) -> list[Entry]:
    """Your latest actions, newest first; ``group`` (a key of ``GROUPS``) narrows them."""
    raw = [r for r in _decisions(session) + _records(session) if not group or r.group == group]
    raw.sort(key=lambda r: r.at, reverse=True)
    raw = raw[:limit]
    ids = {r.opportunity_id for r in raw if r.opportunity_id is not None}
    opportunities = {
        o.id: o
        for o in session.scalars(
            sa.select(models.Opportunity)
            .options(sa_orm.joinedload(models.Opportunity.company))
            .where(models.Opportunity.id.in_(ids))
        )
    }
    company_ids = {r.company_id for r in raw if r.company_id is not None}
    companies = dict(
        session.execute(
            sa.select(models.Company.id, models.Company.name).where(
                models.Company.id.in_(company_ids)
            )
        ).all()
    )
    entries = []
    for r in raw:
        o = opportunities.get(r.opportunity_id) if r.opportunity_id is not None else None
        # a decision about a vacancy that is gone (merged, deleted) is skipped
        if o is None and r.company_id is None:
            continue
        company = o.company.name if o is not None else companies.get(r.company_id, "")
        entries.append(Entry(r.at, r.group, r.what, o, company, r.detail, r.undone))
    return entries

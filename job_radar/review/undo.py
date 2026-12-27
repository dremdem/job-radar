"""Undo of your last decision in the queue (#56).

Every decision you make by hand goes through this module: ``change_state`` for
interested / ignore / applied, ``ignore_with_reason`` for an ignore with a reason. Each
records a ``models.UserAction`` with what the vacancy looked like before (state, when it
changed, the auto-ignore reason) and then changes the vacancy. ``last_action`` finds the
newest action not undone yet, ``describe`` says it in one line for the confirmation
("applied · Backend Engineer — Acme"), and ``undo`` puts the vacancy back and deletes the
reason note the action added. Undo refuses (``UndoConflict``) when the vacancy changed
since, so it never overwrites a newer state.
``check_pace`` guards against an accidental second decision (#146): a decision on another
vacancy sooner than the window after the last one raises ``TooFast``, and the routes ask
you first (docs/queue.md#too-fast). The window is a setting: ``load_too_fast`` /
``save_too_fast``, 0.5 s by default (#150).
The web route is ``POST /undo`` in ``web/routes/queue.py``; the key is Z.
See docs/queue.md#undo.

Usage:
    import job_radar.review.undo as review_undo
"""

import dataclasses
import datetime as dt

import sqlalchemy as sa
import sqlalchemy.orm as sa_orm

import job_radar.models as models
import job_radar.review.cv as review_cv
import job_radar.review.notes as review_notes

# How each state reads in the confirmation, as on the buttons and tabs.
STATE_LABELS = {
    models.OpportunityState.NEW: "To review",
    models.OpportunityState.INTERESTED: "interested",
    models.OpportunityState.IGNORE: "ignore",
    models.OpportunityState.APPLIED: "applied",
    models.OpportunityState.AUTO_IGNORE: "auto-ignore",
}

# Two decisions on different vacancies closer than this, in seconds, are asked about first
# (#146): after a decision the panel opens the next vacancy at once, so a key pressed twice
# by accident would land on a vacancy you have not looked at. Settings → Queue (#150).
TOO_FAST = 0.5
TOO_FAST_MAX = 10.0
TOO_FAST_KEY = "too_fast"


class UndoConflict(ValueError):
    """The vacancy changed after the action, so undoing it would overwrite something newer."""


class TooFast(ValueError):
    """A decision came sooner than the window after the last one, on another vacancy.

    Raised by ``check_pace``; the routes answer 409 and the page asks whether you meant
    it. ``previous`` and ``asked`` are one-line descriptions as in the undo confirmation.
    """

    def __init__(self, previous: str, asked: str, seconds: float) -> None:
        super().__init__(f"Your last decision was {seconds:.1f} s ago: {previous}")
        self.previous = previous
        self.asked = asked
        self.seconds = seconds


@dataclasses.dataclass(frozen=True)
class LastAction:
    """The action ``Z`` offers to undo, with the vacancy it changed, for the confirmation."""

    action: models.UserAction
    opportunity: models.Opportunity
    text: str


def _before(opportunity: models.Opportunity, state: models.OpportunityState) -> models.UserAction:
    # What the vacancy looks like now, taken before anything changes it.
    return models.UserAction(
        opportunity_id=opportunity.id,
        from_state=opportunity.state,
        to_state=state,
        from_state_changed_at=opportunity.state_changed_at,
        from_auto_ignore_reason=opportunity.auto_ignore_reason,
    )


def change_state(
    session: sa_orm.Session, opportunity: models.Opportunity, state: models.OpportunityState
) -> models.UserAction:
    """Move the vacancy to ``state`` by hand and log the decision so it can be undone.

    Your choice replaces the rule's, so the auto-ignore reason is cleared. Does not commit:
    the caller commits.
    """
    action = _before(opportunity, state)
    session.add(action)
    applied = models.OpportunityState.APPLIED
    if state is applied and opportunity.state is not applied:
        # which CV went out with it (docs/cv.md#what-went-out-with-an-application)
        review_cv.record_sent(session, opportunity)
    opportunity.state = state
    opportunity.state_changed_at = dt.datetime.now(dt.UTC)
    opportunity.auto_ignore_reason = None
    return action


def ignore_with_reason(
    session: sa_orm.Session,
    opportunity: models.Opportunity,
    kind: models.NoteKind,
    detail: str | None = None,
    comment: str | None = None,
) -> models.UserAction:
    """``review_notes.ignore_with_reason``, logged so undo can bring the vacancy back and
    delete the reason. Raises ``ValueError`` like it; then nothing is logged."""
    action = _before(opportunity, models.OpportunityState.IGNORE)
    note = review_notes.ignore_with_reason(session, opportunity, kind, detail, comment)
    action.note_id = note.id
    session.add(action)
    session.commit()
    return action


def last_action(session: sa_orm.Session) -> LastAction | None:
    """The newest action not undone yet whose vacancy still exists, or None."""
    rows = session.execute(
        sa.select(models.UserAction, models.Opportunity)
        .join(models.Opportunity, models.Opportunity.id == models.UserAction.opportunity_id)
        .where(models.UserAction.undone_at.is_(None))
        .order_by(models.UserAction.id.desc())
        .limit(1)
    ).first()
    if rows is None:
        return None
    action, opportunity = rows
    return LastAction(action, opportunity, describe(session, action, opportunity))


def describe(
    session: sa_orm.Session, action: models.UserAction, opportunity: models.Opportunity
) -> str:
    """One line for the confirmation: "applied · Backend Engineer — Acme"."""
    what = STATE_LABELS[action.to_state]
    note = session.get(models.OpportunityNote, action.note_id) if action.note_id else None
    if note is not None:
        what = f"ignore ({review_notes.describe(note)})"
    return f"{what} · {opportunity.title} — {opportunity.company.name}"


def check_pace(
    session: sa_orm.Session,
    opportunity: models.Opportunity,
    state: models.OpportunityState,
    reason: models.OpportunityNote | None = None,
    now: dt.datetime | None = None,
) -> None:
    """Raise ``TooFast`` when the newest decision not undone was on another vacancy sooner
    than the window of ``load_too_fast`` ago (#146); a window of 0 never raises.

    A decision on the same vacancy is never too fast: that is changing your mind.
    ``reason`` is the ignore reason about to be added (not stored), only for the text.
    """
    window = load_too_fast(session)
    if window <= 0:
        return
    last = last_action(session)
    if last is None or last.opportunity.id == opportunity.id:
        return
    now = now or dt.datetime.now(dt.UTC)
    created = last.action.created_at
    # SQLite gives back naive datetimes; they are UTC.
    if created.tzinfo is None:
        created = created.replace(tzinfo=dt.UTC)
    since = now - created
    if since.total_seconds() >= window:
        return
    what = STATE_LABELS[state]
    if reason is not None:
        what = f"ignore ({review_notes.describe(reason)})"
    asked = f"{what} · {opportunity.title} — {opportunity.company.name}"
    raise TooFast(last.text, asked, max(since.total_seconds(), 0.0))


def load_too_fast(session: sa_orm.Session) -> float:
    """The window of ``check_pace`` in seconds, from Settings → Queue; 0.5 by default."""
    row = session.get(models.AppSetting, TOO_FAST_KEY)
    if row is None or isinstance(row.value, bool) or not isinstance(row.value, int | float):
        return TOO_FAST
    return float(row.value)


def save_too_fast(session: sa_orm.Session, seconds: float) -> None:
    """Store the window of ``check_pace``, in seconds; 0 turns the question off."""
    row = session.get(models.AppSetting, TOO_FAST_KEY) or models.AppSetting(key=TOO_FAST_KEY)
    row.value = seconds
    session.add(row)
    session.commit()


def undo(session: sa_orm.Session, action_id: int) -> models.Opportunity:
    """Put the vacancy back as it was before the action and mark the action undone.

    Raises ``LookupError`` when there is no such action (or it is undone already) and
    ``UndoConflict`` when the vacancy is no longer in the state the action left it in.
    """
    action = session.get(models.UserAction, action_id)
    if action is None or action.undone_at is not None:
        raise LookupError("Nothing to undo")
    opportunity = session.get(models.Opportunity, action.opportunity_id)
    if opportunity is None:
        raise LookupError("The vacancy is gone")
    if opportunity.state is not action.to_state:
        raise UndoConflict(
            f"The vacancy is {STATE_LABELS[opportunity.state]} now, not "
            f"{STATE_LABELS[action.to_state]}: it changed after this action"
        )
    applied = models.OpportunityState.APPLIED
    if action.to_state is applied and action.from_state is not applied:
        # not applied after all: no CV went out
        opportunity.cv_sent = opportunity.cv_sent_version = None
    opportunity.state = action.from_state
    opportunity.state_changed_at = action.from_state_changed_at
    opportunity.auto_ignore_reason = action.from_auto_ignore_reason
    if action.note_id is not None and (note := session.get(models.OpportunityNote, action.note_id)):
        session.delete(note)
    action.undone_at = dt.datetime.now(dt.UTC)
    session.commit()
    return opportunity

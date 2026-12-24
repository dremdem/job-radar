"""The queue of deep analyses by Claude and the workers that run them.

``enqueue`` and ``enqueue_new_descriptions`` add vacancies with a description to the
queue as ``ClaudeAnalysis`` rows; the ``Worker`` runs them in a pool of background
threads within the daily cap from ``ClaudeSettings``, and answers chat questions
(``ask``) by continuing the analysis session. A vacancy without a finished analysis gets
a chat-only session instead (a row with state ``chat``, #85), started by its first question
with what is stored about the vacancy. ``status`` and ``latest_matches`` feed the
queue page. See docs/claude.md.

Usage:
    import job_radar.ai.claude.analysis as claude_analysis
"""

import dataclasses
import datetime as dt
import pathlib
import threading
import time
import typing as t
import uuid

import sqlalchemy as sa
import sqlalchemy.orm as sa_orm

import job_radar.ai.claude.memory as claude_memory
import job_radar.ai.claude.prompt as claude_prompt
import job_radar.ai.claude.runner as claude_runner
import job_radar.ai.local.analysis as local_analysis
import job_radar.models as models
import job_radar.profile.stack as profile_stack
import job_radar.profile.variants as profile_variants
import job_radar.review.auto_ignore as review_auto_ignore
import job_radar.review.cv as review_cv
import job_radar.scoring.description as scoring_description

SETTINGS_KEY = "claude"
MODELS = ("sonnet", "opus", "haiku")
LANGUAGES = ("Russian", "English")
PENDING = ("queued", "running")
# A chat-only session (#85): a row in claude_analyses that is not an analysis.
CHAT = "chat"


MAX_PARALLEL = 8
USAGE_PAUSE = dt.timedelta(minutes=15)


@dataclasses.dataclass(frozen=True)
class ClaudeSettings:
    """Claude options from the Settings page: model, daily cap, language and more."""

    model: str = "sonnet"
    daily_cap: int = 30
    language: str = "Russian"
    # analyses at once, 1..MAX_PARALLEL (#197)
    parallel: int = 4
    # the chat may search the web, never the analysis (#213)
    chat_web: bool = True
    # queue new descriptions without the Analyze button (#264)
    auto_analyze: bool = True


def load_claude_settings(session: sa_orm.Session) -> ClaudeSettings:
    row = session.get(models.AppSetting, SETTINGS_KEY)
    if row is None or not isinstance(row.value, dict):
        return ClaudeSettings()
    known = {k: v for k, v in row.value.items() if k in ClaudeSettings.__dataclass_fields__}
    return ClaudeSettings(**known)


def save_claude_settings(session: sa_orm.Session, value: ClaudeSettings) -> None:
    row = session.get(models.AppSetting, SETTINGS_KEY) or models.AppSetting(key=SETTINGS_KEY)
    row.value = dataclasses.asdict(value)
    session.add(row)
    session.commit()


def latest(session: sa_orm.Session, opportunity_id: int) -> models.ClaudeAnalysis | None:
    """The latest analysis of a vacancy, whatever its state; chat-only sessions are not."""
    return session.scalar(
        sa.select(models.ClaudeAnalysis)
        .where(
            models.ClaudeAnalysis.opportunity_id == opportunity_id,
            models.ClaudeAnalysis.state != CHAT,
        )
        .order_by(models.ClaudeAnalysis.id.desc())
        .limit(1)
    )


def enqueue(session: sa_orm.Session, opportunity_ids: list[int]) -> int:
    """Queue the vacancies that are not queued or running already and have a description
    (there is nothing to analyze without one, #146). Returns how many were queued."""
    model = load_claude_settings(session).model
    added = 0
    for opportunity_id in dict.fromkeys(opportunity_ids):
        opportunity = session.get(models.Opportunity, opportunity_id)
        if opportunity is None or not scoring_description.latest_description(opportunity):
            continue
        current = latest(session, opportunity_id)
        if current is not None and current.state in PENDING:
            continue
        session.add(
            models.ClaudeAnalysis(
                opportunity_id=opportunity_id,
                model=model,
                prompt_version=claude_prompt.PROMPT_VERSION,
            )
        )
        added += 1
    session.commit()
    return added


def enqueue_new_descriptions(session: sa_orm.Session) -> int:
    """Queue every To review vacancy that has a description and was never analyzed (#264),
    whatever brought the description: Descriptions, Chrome fill, bookmarklet, Sync."""
    ids = session.scalars(
        sa.select(models.Opportunity.id).where(
            models.Opportunity.state == models.OpportunityState.NEW,
            sa.exists().where(
                models.SourceRecord.opportunity_id == models.Opportunity.id,
                models.JobSnapshot.source_record_id == models.SourceRecord.id,
            ),
            ~sa.exists().where(
                models.ClaudeAnalysis.opportunity_id == models.Opportunity.id,
                models.ClaudeAnalysis.state != CHAT,
            ),
        )
    ).all()
    return enqueue(session, list(ids)) if ids else 0


def without_description(session: sa_orm.Session, opportunity_ids: list[int]) -> int:
    """How many of these vacancies have no description (and so are not queued)."""
    found = (session.get(models.Opportunity, i) for i in dict.fromkeys(opportunity_ids))
    return sum(1 for o in found if o is not None and not scoring_description.latest_description(o))


def latest_matches(session: sa_orm.Session) -> dict[int, int]:
    """Claude's match % per vacancy, from its latest finished analysis (#207)."""
    rows = session.execute(
        sa.select(models.ClaudeAnalysis.opportunity_id, models.ClaudeAnalysis.result)
        .where(models.ClaudeAnalysis.state == "done", models.ClaudeAnalysis.result.is_not(None))
        .order_by(models.ClaudeAnalysis.id)
    )
    matches: dict[int, int] = {}
    for opportunity_id, result in rows:
        match = (result or {}).get("match")
        if isinstance(match, int | float):
            matches[opportunity_id] = int(match)
    return matches


def messages(session: sa_orm.Session, opportunity_id: int) -> list[models.ClaudeMessage]:
    return list(
        session.scalars(
            sa.select(models.ClaudeMessage)
            .where(models.ClaudeMessage.opportunity_id == opportunity_id)
            .order_by(models.ClaudeMessage.id)
        )
    )


def chat_session(session: sa_orm.Session, opportunity_id: int) -> models.ClaudeAnalysis | None:
    """The session the chat continues: the newest finished analysis or chat-only session."""
    return session.scalar(
        sa.select(models.ClaudeAnalysis)
        .where(
            models.ClaudeAnalysis.opportunity_id == opportunity_id,
            models.ClaudeAnalysis.state.in_(("done", CHAT)),
            models.ClaudeAnalysis.session_id.is_not(None),
        )
        .order_by(models.ClaudeAnalysis.id.desc())
        .limit(1)
    )


def ask(session: sa_orm.Session, opportunity_id: int, text: str) -> models.ClaudeMessage | None:
    """Queue a chat question; None when it is empty.

    Without a finished analysis the question goes to a chat-only session, created here and
    started by the worker with what is stored about the vacancy (#85)."""
    if not text.strip():
        return None
    analysis = chat_session(session, opportunity_id)
    if analysis is None:
        analysis = models.ClaudeAnalysis(
            opportunity_id=opportunity_id,
            model=load_claude_settings(session).model,
            prompt_version=CHAT,
            state=CHAT,
            session_id=str(uuid.uuid4()),
        )
        session.add(analysis)
        session.flush()
    message = models.ClaudeMessage(
        opportunity_id=opportunity_id,
        analysis_id=analysis.id,
        role="user",
        text=text.strip(),
        state="queued",
    )
    session.add(message)
    session.commit()
    return message


def chat_pending(session: sa_orm.Session, opportunity_id: int) -> bool:
    return bool(
        session.scalar(
            sa.select(models.ClaudeMessage.id).where(
                models.ClaudeMessage.opportunity_id == opportunity_id,
                models.ClaudeMessage.state.in_(PENDING),
            )
        )
    )


@dataclasses.dataclass(frozen=True)
class QueueStatus:
    """What the queue page shows about analyses: queued, running, done today."""

    queued: int
    running: int
    done_today: int
    daily_cap: int
    # vacancies finished in the last minutes, for live row updates
    recent: list[int]

    @property
    def pending(self) -> int:
        return self.queued + self.running

    @property
    def capped(self) -> bool:
        return self.queued > 0 and self.done_today >= self.daily_cap


def _today(now: dt.datetime) -> dt.datetime:
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


def _done_today(session: sa_orm.Session, now: dt.datetime) -> int:
    return session.scalar(
        sa.select(sa.func.count(models.ClaudeAnalysis.id)).where(
            models.ClaudeAnalysis.state.in_(("done", "failed")),
            models.ClaudeAnalysis.started_at >= _today(now),
        )
    )


def status(session: sa_orm.Session, now: dt.datetime | None = None) -> QueueStatus:
    now = now or dt.datetime.now(dt.UTC)
    counts = dict(
        session.execute(
            sa.select(models.ClaudeAnalysis.state, sa.func.count(models.ClaudeAnalysis.id))
            .where(models.ClaudeAnalysis.state.in_(PENDING))
            .group_by(models.ClaudeAnalysis.state)
        ).all()
    )
    recent = session.scalars(
        sa.select(models.ClaudeAnalysis.opportunity_id).where(
            models.ClaudeAnalysis.state.in_(("done", "failed")),
            models.ClaudeAnalysis.finished_at >= now - dt.timedelta(minutes=10),
        )
    ).all()
    return QueueStatus(
        queued=counts.get("queued", 0),
        running=counts.get("running", 0),
        done_today=_done_today(session, now),
        daily_cap=load_claude_settings(session).daily_cap,
        recent=list(recent),
    )


def _check_quotes(result: dict[str, t.Any], text: str) -> dict[str, t.Any]:
    """Mark every quote as found in the description or not (`quote_ok`)."""

    def mark(item: dict[str, t.Any]) -> None:
        quote = str(item.get("quote") or "")
        item["quote_ok"] = bool(quote) and local_analysis.quote_in_text(quote, text)

    if isinstance(result.get("location"), dict):
        mark(result["location"])
    for key in ("strengths", "gaps", "red_flags"):
        for item in result.get(key) or []:
            if isinstance(item, dict):
                mark(item)
    return result


class Worker:
    """Runs queued analyses in a pool of background threads (#197) and answers chat
    questions in a thread of its own, so they never wait behind analyses."""

    def __init__(
        self,
        session_factory: sa_orm.sessionmaker,
        runner: claude_runner.Runner,
        *,
        profile_path: pathlib.Path,
        cv_path: pathlib.Path | None,
        cv_dir: pathlib.Path | None = None,
        idle_wait: float = 5.0,
    ):
        self.session_factory = session_factory
        self.runner = runner
        self.profile_path = profile_path
        self.cv_paths = profile_variants.Paths(cv_path, cv_dir)
        self.idle_wait = idle_wait
        # pauses before attempts 2 and 3
        self.retry_waits: tuple[float, ...] = (10.0, 30.0)
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        # one thread at a time picks the next vacancy
        self._claim = threading.Lock()
        # after the subscription's usage limit
        self.paused_until: dt.datetime | None = None

    def start(self) -> None:
        with self.session_factory() as session:
            # A restart interrupted these: run them again.
            for row in session.scalars(
                sa.select(models.ClaudeAnalysis).where(models.ClaudeAnalysis.state == "running")
            ):
                # A new session id: claude refuses one it has already seen.
                row.state, row.started_at, row.session_id = "queued", None, None
            for message in session.scalars(
                sa.select(models.ClaudeMessage).where(models.ClaudeMessage.state == "running")
            ):
                message.state = "queued"
            session.commit()
        loops = [("claude-chat", self._chat_loop)] + [
            (f"claude-worker-{n}", lambda n=n: self._analysis_loop(n)) for n in range(MAX_PARALLEL)
        ]
        for name, target in loops:
            thread = threading.Thread(target=target, daemon=True, name=name)
            thread.start()
            self._threads.append(thread)

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def wake(self) -> None:
        self._wake.set()

    def _idle(self) -> None:
        # Every thread sleeps until woken; the event stays set briefly so all of them see it.
        if self._wake.wait(self.idle_wait):
            time.sleep(0.05)
            self._wake.clear()

    def _chat_loop(self) -> None:
        while not self._stop.is_set():
            try:
                worked = self._answer_once()
            except Exception:
                # never kill the thread; the row says what failed
                worked = False
            if not worked:
                self._idle()

    def _analysis_loop(self, slot: int) -> None:
        while not self._stop.is_set():
            try:
                with self.session_factory() as session:
                    parallel = load_claude_settings(session).parallel
                active = slot < max(1, min(MAX_PARALLEL, parallel))
                worked = active and self._analyze_once()
            except Exception:
                # never kill the thread; the row says what failed
                worked = False
            if not worked:
                self._idle()

    def _cv(self, session: sa_orm.Session, job: models.ClaudeAnalysis) -> str | None:
        """The text of the CV of the vacancy as it is now: with several CVs the variant
        in effect for it (docs/cv.md#the-cv-of-a-vacancy). The run remembers which one
        it read, by name and version."""
        variant = review_cv.of(session, job.opportunity, self.cv_paths).variant
        if variant is None:
            job.cv_variant = job.cv_version = None
            return None
        job.cv_variant, job.cv_version = variant.name, variant.cv.digest
        return variant.cv.text

    def run_once(self, now: dt.datetime | None = None) -> bool:
        """Answer the oldest chat question, else run the oldest queued analysis.

        Returns False when there was nothing to run. Tests drive the worker with it."""
        return self._answer_once() or self._analyze_once(now)

    def _claim_next(
        self, session: sa_orm.Session, now: dt.datetime
    ) -> models.ClaudeAnalysis | None:
        """Mark the oldest queued vacancy as running, unless capped or paused."""
        with self._claim:
            if self.paused_until is not None and now < self.paused_until:
                return None
            settings = load_claude_settings(session)
            if settings.auto_analyze:
                enqueue_new_descriptions(session)
            running = session.scalar(
                sa.select(sa.func.count(models.ClaudeAnalysis.id)).where(
                    models.ClaudeAnalysis.state == "running"
                )
            )
            if _done_today(session, now) + running >= settings.daily_cap:
                return None
            job_id = session.scalar(
                sa.select(models.ClaudeAnalysis.id)
                .where(models.ClaudeAnalysis.state == "queued")
                .order_by(models.ClaudeAnalysis.id)
                .limit(1)
            )
            if job_id is None:
                return None
            taken = session.execute(
                sa.update(models.ClaudeAnalysis)
                .where(models.ClaudeAnalysis.id == job_id, models.ClaudeAnalysis.state == "queued")
                .values(state="running", started_at=now)
            )
            session.commit()
            if taken.rowcount != 1:
                return None
            job = session.get(models.ClaudeAnalysis, job_id)
            session.refresh(job)
            job.session_id = job.session_id or str(uuid.uuid4())
            session.commit()
            return job

    def _analyze_once(self, now: dt.datetime | None = None) -> bool:
        with self.session_factory() as session:
            now = now or dt.datetime.now(dt.UTC)
            job = self._claim_next(session, now)
            if job is None:
                return False
            settings = load_claude_settings(session)

            o = job.opportunity
            description = scoring_description.latest_description(o)
            if not description:
                job.state, job.error = "failed", "no description saved for this vacancy"
                job.finished_at = dt.datetime.now(dt.UTC)
                session.commit()
                return True
            prompt = claude_prompt.analysis_prompt(
                cv=self._cv(session, job),
                profile=profile_stack.current_profile(self.profile_path),
                title=o.title,
                company=o.company.name,
                location=o.location,
                salary=o.salary,
                description=description,
                memory=claude_memory.prompt_section(session),
            )
            reply, error = None, None
            for attempt in range(1 + len(self.retry_waits)):
                if attempt:
                    time.sleep(self.retry_waits[attempt - 1])
                    # claude refuses a reused session id
                    job.session_id = str(uuid.uuid4())
                job.attempts = attempt + 1
                session.commit()
                try:
                    reply = self.runner.run(
                        prompt,
                        system=claude_prompt.system_prompt(settings.language),
                        model=job.model,
                        schema=claude_prompt.SCHEMA,
                        session_id=job.session_id,
                    )
                    if not isinstance(reply.structured, dict):
                        raise claude_runner.ClaudeError(
                            "the answer has no structured result", transient=True
                        )
                    error = None
                    break
                except Exception as e:
                    # transient ones are retried; the rest shown on the row
                    error = e
                    if claude_runner.is_usage_limit(str(e)):
                        # The subscription's limit: back to the queue, pause new ones (#197).
                        self.paused_until = dt.datetime.now(dt.UTC) + USAGE_PAUSE
                        until = self.paused_until.astimezone().strftime("%H:%M")
                        job.state, job.started_at, job.session_id = "queued", None, None
                        job.error = f"{e} · paused until {until}, then retried"
                        session.commit()
                        return True
                    if not getattr(e, "transient", False):
                        break
            if error is not None:
                job.state, job.error = "failed", str(error) or error.__class__.__name__
            else:
                job.state, job.error = "done", None
                job.result = _check_quotes(dict(reply.structured), description)
                job.session_id = reply.session_id or job.session_id
                job.cost_usd = reply.cost_usd
            job.finished_at = dt.datetime.now(dt.UTC)
            session.commit()
            # #245
            if error is None and review_auto_ignore.apply_claude_rule(session, o):
                session.commit()
            return True

    def _answer_once(self) -> bool:
        """Chat questions go first: someone is waiting on the page. Not capped."""
        with self.session_factory() as session:
            question = session.scalar(
                sa.select(models.ClaudeMessage)
                .where(models.ClaudeMessage.state == "queued", models.ClaudeMessage.role == "user")
                .order_by(models.ClaudeMessage.id)
                .limit(1)
            )
            if question is None:
                return False
            question.state = "running"
            session.commit()
            analysis = question.analysis
            settings = load_claude_settings(session)
            system = "\n\n".join(
                (
                    claude_prompt.chat_system_prompt(settings.language, web=settings.chat_web),
                    claude_memory.prompt_section(session),
                    claude_memory.WRITE_RULES,
                )
            )
            starting = analysis.state == CHAT and not _has_answers(session, analysis)
            if starting:
                # claude refuses a session id it has seen, even from a failed start
                analysis.session_id = str(uuid.uuid4())
                session.commit()
            try:
                if starting:
                    reply = self.runner.run(
                        self._chat_start(session, question),
                        system=system,
                        model=analysis.model,
                        session_id=analysis.session_id,
                        web=settings.chat_web,
                    )
                else:
                    reply = self.runner.run(
                        question.text,
                        system=system,
                        model=analysis.model,
                        resume=analysis.session_id,
                        web=settings.chat_web,
                    )
            except Exception as e:
                # shown under the question; ask again to retry
                question.state, question.error = "failed", str(e) or e.__class__.__name__
            else:
                question.state, question.error = "done", None
                if starting:
                    analysis.session_id = reply.session_id or analysis.session_id
                    analysis.finished_at = dt.datetime.now(dt.UTC)
                text, note = claude_memory.apply_reply(session, reply.text, question.opportunity_id)
                session.add(
                    models.ClaudeMessage(
                        opportunity_id=question.opportunity_id,
                        analysis_id=analysis.id,
                        role="assistant",
                        text=text,
                        memory_note=note,
                    )
                )
            session.commit()
            return True

    def _chat_start(self, session: sa_orm.Session, question: models.ClaudeMessage) -> str:
        """The first message of a chat-only session: the vacancy, its history, the question."""
        o = session.get(models.Opportunity, question.opportunity_id)
        return claude_prompt.chat_start_prompt(
            cv=self._cv(session, question.analysis),
            profile=profile_stack.current_profile(self.profile_path),
            title=o.title,
            company=o.company.name,
            location=o.location,
            salary=o.salary,
            links=[r.url for r in o.source_records if r.url],
            description=scoring_description.latest_description(o),
            history=_history(session, o),
            question=question.text,
        )


def _has_answers(session: sa_orm.Session, analysis: models.ClaudeAnalysis) -> bool:
    return bool(
        session.scalar(
            sa.select(models.ClaudeMessage.id)
            .where(
                models.ClaudeMessage.analysis_id == analysis.id,
                models.ClaudeMessage.role == "assistant",
            )
            .limit(1)
        )
    )


def _history(session: sa_orm.Session, o: models.Opportunity) -> list[str]:
    """What is stored about the vacancy and its company, as dated lines, oldest first."""
    lines: list[tuple[dt.datetime, str]] = []

    def add(at: dt.datetime, *parts: str | None) -> None:
        when = at if at.tzinfo else at.replace(tzinfo=dt.UTC)
        lines.append((when, " · ".join([when.strftime("%Y-%m-%d"), *(p for p in parts if p)])))

    for e in session.scalars(
        sa.select(models.CompanyEvent).where(
            models.CompanyEvent.company_id == o.company_id,
            sa.or_(
                models.CompanyEvent.opportunity_id == o.id,
                models.CompanyEvent.opportunity_id.is_(None),
            ),
            models.CompanyEvent.kind.not_in(models.FILL_EVENT_KINDS),
        )
    ):
        add(e.at, e.kind.replace("_", " "), e.comment)
    for a in session.scalars(
        sa.select(models.Application).where(models.Application.company_id == o.company_id)
    ):
        add(a.applied_at, f"application: {a.status}", a.role, a.notes)
    for r in session.scalars(
        sa.select(models.Rejection).where(models.Rejection.company_id == o.company_id)
    ):
        add(r.rejected_at, "rejection", r.role)
    for n in session.scalars(
        sa.select(models.OpportunityNote).where(models.OpportunityNote.opportunity_id == o.id)
    ):
        add(n.created_at, f"note ({n.kind.value.replace('_', ' ')})", n.detail, n.comment)
    return [text for _, text in sorted(lines, key=lambda x: x[0])]

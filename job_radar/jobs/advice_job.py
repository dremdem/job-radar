"""One run of Claude's advice on the CV at a time, for the button of the Analytics page.

``AdviceJob`` runs the work in a thread and remembers the period it is for, so the page
can say that Claude is writing and poll until it is done. The advice itself, or its
failure, is stored by the work; when the run stored nothing (the usage limit, nothing
to compare the CV with), ``note`` says why. See docs/analytics.md#the-advice-by-claude.

Usage:
    import job_radar.jobs.advice_job as jobs_advice_job
"""

import collections.abc as cabc
import dataclasses
import datetime as dt
import threading

IDLE = "idle"
RUNNING = "running"


@dataclasses.dataclass
class AdviceJob:
    """The one on-demand run of the CV advice of the web UI: whether it runs, for which
    period, and what the last run said when it stored nothing."""

    state: str = IDLE
    # the first day of the period the run is, or was, for
    period_start: dt.date | None = None
    note: str = ""
    _lock: threading.Lock = dataclasses.field(default_factory=threading.Lock, repr=False)
    _thread: threading.Thread | None = dataclasses.field(default=None, repr=False)

    def start(self, period_start: dt.date, work: cabc.Callable[[], str]) -> bool:
        """Start ``work`` for a period unless a run is going. ``work`` returns the note
        of the run, empty when it stored its result. Returns whether a run started."""
        with self._lock:
            if self.state == RUNNING:
                return False
            self.state, self.period_start, self.note = RUNNING, period_start, ""
            self._thread = threading.Thread(target=self._run, args=(work,), daemon=True)
        self._thread.start()
        return True

    def running(self, period_start: dt.date) -> bool:
        """Whether a run for this period is going."""
        return self.state == RUNNING and self.period_start == period_start

    def said(self, period_start: dt.date) -> str:
        """The note of the last finished run, when it was for this period."""
        return self.note if self.state == IDLE and self.period_start == period_start else ""

    def wait(self, timeout: float | None = None) -> None:
        """Wait for the run that is going, if any."""
        thread = self._thread
        if thread is not None:
            thread.join(timeout)

    def _run(self, work: cabc.Callable[[], str]) -> None:
        try:
            note = work()
        except Exception as error:
            # shown under the block; the server keeps running
            note = f"The run failed: {str(error) or error.__class__.__name__}."
        with self._lock:
            self.state, self.note = IDLE, note

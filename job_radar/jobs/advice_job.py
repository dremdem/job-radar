"""One run of Claude's advice on the CV at a time, for the button of the Analytics page.

``AdviceJob`` runs the work in a thread and remembers what it is for (the period, and
the CV when it is not the default one), so the page can say that Claude is writing and
poll until it is done. The advice itself, or its
failure, is stored by the work; when the run stored nothing (the usage limit, nothing
to compare the CV with), ``note`` says why. See docs/analytics.md#the-advice-by-claude.

Usage:
    import job_radar.jobs.advice_job as jobs_advice_job
"""

import collections.abc as cabc
import dataclasses
import threading

IDLE = "idle"
RUNNING = "running"


@dataclasses.dataclass
class AdviceJob:
    """The one on-demand run of the CV advice of the web UI: whether it runs, for which
    period and CV, and what the last run said when it stored nothing."""

    state: str = IDLE
    # what the run is, or was, for: the first day of the period, or that and the CV
    key: cabc.Hashable | None = None
    note: str = ""
    _lock: threading.Lock = dataclasses.field(default_factory=threading.Lock, repr=False)
    _thread: threading.Thread | None = dataclasses.field(default=None, repr=False)

    def start(self, key: cabc.Hashable, work: cabc.Callable[[], str]) -> bool:
        """Start ``work`` for ``key`` unless a run is going. ``work`` returns the note
        of the run, empty when it stored its result. Returns whether a run started."""
        with self._lock:
            if self.state == RUNNING:
                return False
            self.state, self.key, self.note = RUNNING, key, ""
            self._thread = threading.Thread(target=self._run, args=(work,), daemon=True)
        self._thread.start()
        return True

    def running(self, key: cabc.Hashable) -> bool:
        """Whether a run for this is going."""
        return self.state == RUNNING and self.key == key

    def said(self, key: cabc.Hashable) -> str:
        """The note of the last finished run, when it was for this."""
        return self.note if self.state == IDLE and self.key == key else ""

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

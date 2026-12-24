"""Tests for job_radar.jobs.advice_job: the one background run behind the button of the
CV advice (docs/analytics.md#the-advice-by-claude).
"""

import datetime as dt
import threading

import job_radar.jobs.advice_job as jobs_advice_job

WEEK = dt.date(2026, 12, 7)
OTHER = dt.date(2026, 12, 14)


def test_a_run_is_started_once_and_remembers_its_period():
    job = jobs_advice_job.AdviceJob()
    gate = threading.Event()

    def work() -> str:
        gate.wait(5)
        return ""

    assert job.start(WEEK, work)
    assert job.running(WEEK) and not job.running(OTHER)
    # one at a time, whatever the period
    assert not job.start(OTHER, work)
    gate.set()
    job.wait(5)
    assert not job.running(WEEK) and job.said(WEEK) == ""
    assert job.start(OTHER, lambda: "")
    job.wait(5)


def test_the_note_of_a_run_that_stored_nothing_is_kept_for_its_period():
    job = jobs_advice_job.AdviceJob()
    job.start(WEEK, lambda: "Claude's usage limit is reached.")
    job.wait(5)
    assert job.said(WEEK) == "Claude's usage limit is reached."
    assert job.said(OTHER) == ""
    # the next run starts clean
    job.start(WEEK, lambda: "")
    job.wait(5)
    assert job.said(WEEK) == ""


def test_a_run_that_raises_says_so_and_the_job_is_free_again():
    job = jobs_advice_job.AdviceJob()

    def work() -> str:
        raise RuntimeError("no database")

    job.start(WEEK, work)
    job.wait(5)
    assert job.said(WEEK) == "The run failed: no database."
    assert job.state == jobs_advice_job.IDLE

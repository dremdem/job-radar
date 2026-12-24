"""Tests for job_radar.review.reasons: the reasons given by hand, written by the
auto-ignore rules and named by Claude all become one ``Reason`` with a group from the
same set (docs/analytics.md#ignore-reasons).
"""

import pytest

import job_radar.dedup as dedup
import job_radar.models as models
import job_radar.review.auto_ignore as review_auto_ignore
import job_radar.review.reasons as review_reasons

KIND = models.NoteKind


@pytest.mark.parametrize(
    ("kind", "detail", "group"),
    [
        (KIND.ONLY_LOCATION, "USA", "location"),
        (KIND.LANGUAGE, "German", "language"),
        (KIND.STACK, "Java", "stack"),
        (KIND.SENIORITY, None, "seniority"),
        (KIND.SALARY, "too low", "salary"),
        (KIND.CONTRACT, None, "contract"),
        (KIND.WORK_FORMAT, "hybrid", "work_format"),
        (KIND.OTHER, None, "other"),
    ],
)
def test_a_reason_given_by_hand(kind, detail, group):
    assert review_reasons.from_note(kind, detail) == review_reasons.Reason(
        group, detail or "", review_reasons.HAND
    )


def test_a_free_note_is_not_a_reason():
    assert review_reasons.from_note(KIND.NOTE, "call them on Monday") is None


def test_every_note_kind_is_known():
    for kind in KIND:
        reason = review_reasons.from_note(kind, None)
        assert (reason is None) == (kind is KIND.NOTE), kind


@pytest.mark.parametrize(
    ("text", "group", "detail"),
    [
        (review_auto_ignore.UNAVAILABLE_REASON, "closed", "not available"),
        (review_auto_ignore.NOT_ACCEPTING_REASON, "closed", "not accepting applications"),
        ("country: India (Bangalore, Karnataka, India)", "location", "India"),
        ("Acme (Europe) rejected you on 2026-11-02", "company", "rejected you"),
        ("applied to Acme on 2026-11-02", "company", "already applied"),
        ("ignored another Acme vacancy on 2026-11-02", "company", "ignored another vacancy"),
        ("stack in title: Java", "stack", "Java"),
        ("no Python in the description", "stack", "no Python"),
        ("hybrid / on-site", "work_format", "hybrid / on-site"),
        ("language: German", "language", "German"),
        ("AI: hybrid / on-site", "work_format", "hybrid / on-site"),
        ("AI: on-site", "work_format", "on-site"),
        ("AI: only for US residents", "location", "US residents"),
    ],
)
def test_a_reason_written_by_a_rule(text, group, detail):
    assert review_reasons.from_rule(text) == review_reasons.Reason(
        group, detail, review_reasons.RULE
    )


@pytest.mark.parametrize(
    ("text", "group", "detail"),
    [
        ("Claude: location: EU only", "location", "EU only"),
        (
            "Claude: hybrid / on-site: 3 days in the London office",
            "work_format",
            "3 days in the London office",
        ),
        ("Claude: hybrid / on-site", "work_format", ""),
        ("Claude: stack: Go and Kubernetes: no Python", "stack", "Go and Kubernetes: no Python"),
        ("Claude: seniority", "seniority", ""),
        ("Claude: other: a staffing agency", "other", "a staffing agency"),
        ("Claude: skip", "none", ""),
    ],
)
def test_a_reason_written_by_the_claude_rule(text, group, detail):
    assert review_reasons.from_rule(text) == review_reasons.Reason(
        group, detail, review_reasons.CLAUDE
    )


def test_an_unknown_rule_text_is_kept_as_other():
    assert review_reasons.from_rule("a rule of the future") == review_reasons.Reason(
        "other", "a rule of the future", review_reasons.RULE
    )
    assert review_reasons.from_rule(None).group == "none"


def test_the_texts_of_the_claude_rule_are_read_back(session):
    """What review.auto_ignore writes for every kind Claude can name comes back as that
    kind, so the two modules cannot drift apart."""
    company = dedup.get_or_create_company(session, "Acme")
    for n, kind in enumerate(review_auto_ignore.CLAUDE_KINDS):
        opportunity = models.Opportunity(title=f"Role {n}", company=company)
        session.add(opportunity)
        session.flush()
        session.add(
            models.ClaudeAnalysis(
                opportunity_id=opportunity.id,
                state="done",
                model="test",
                prompt_version="1",
                result={"verdict": "skip", "ignore_reason": {"kind": kind, "detail": "why"}},
            )
        )
        session.flush()
        text = review_auto_ignore.claude_reason(
            session, opportunity, review_auto_ignore.Rules(claude_any=True)
        )
        assert review_reasons.from_rule(text) == review_reasons.Reason(
            kind, "why", review_reasons.CLAUDE
        ), text


@pytest.mark.parametrize(
    ("result", "expected"),
    [
        (
            {"verdict": "skip", "ignore_reason": {"kind": "location", "detail": " EU  only "}},
            ("location", "EU only"),
        ),
        (
            {"verdict": "skip", "ignore_reason": {"kind": "other", "detail": "agency"}},
            ("other", "agency"),
        ),
        ({"verdict": "skip", "ignore_reason": {"kind": "none", "detail": ""}}, ("none", "")),
        # an analysis older than the reason field
        ({"verdict": "skip"}, ("none", "")),
    ],
)
def test_the_reason_of_a_skip_verdict(result, expected):
    reason = review_reasons.from_claude(result)
    assert (reason.group, reason.detail, reason.origin) == (*expected, review_reasons.CLAUDE)


def test_no_reason_without_a_skip_verdict():
    assert (
        review_reasons.from_claude({"verdict": "apply", "ignore_reason": {"kind": "none"}}) is None
    )
    assert review_reasons.from_claude({"verdict": "maybe"}) is None
    assert review_reasons.from_claude(None) is None


def test_every_group_a_reason_can_get_is_listed():
    kinds = {"location", "work_format", "language", "stack", "seniority", "salary", "contract"}
    assert kinds | {"company", "closed", "other", "none"} == set(review_reasons.GROUPS)

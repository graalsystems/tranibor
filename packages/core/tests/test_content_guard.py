"""The content checks that read text (S91-26, ADR 0257 section 7)."""

from __future__ import annotations

import asyncio

import pytest
from tranibor_contracts.permissions import (
    ContentPolicy,
    DeniedTopicsGuard,
    GroundingGuard,
    ModerationGuard,
    PiiGuard,
)
from tranibor_core.content_guard import (
    ContentJudge,
    JudgeUnavailable,
    Outcome,
    Verdict,
    detect_pii,
    grounding_score,
    mask_pii,
    merge_content,
    run_checks,
    undetectable,
    unjudged,
)


def test_each_detectable_type_is_found_and_masked() -> None:
    text = (
        "Mail jane.doe@example.com, call +33 6 12 34 56 78, "
        "IBAN FR76 3000 6000 0112 3456 7890 189, card 4242 4242 4242 4242, NIR 1 84 12 76 451 089 46."
    )
    masked, counts = mask_pii(text, ["email", "phone", "iban", "card", "national_id"])
    assert counts == {"email": 1, "phone": 1, "iban": 1, "card": 1, "national_id": 1}, masked
    assert "jane.doe" not in masked and "4242" not in masked and "[PII:iban]" in masked


def test_a_number_without_a_check_digit_is_not_personal_data() -> None:
    text = "Order 4242 4242 4242 4243, ref FR76 3000 6000 0112 3456 7890 180, build 1234567890123."
    assert detect_pii(text, ["card", "iban"]) == []


def test_only_the_asked_types_are_read() -> None:
    masked, counts = mask_pii("jane@example.com 06 12 34 56 78", ["email"])
    assert counts == {"email": 1} and "06 12 34 56 78" in masked


def test_a_card_is_not_also_a_phone() -> None:
    _, counts = mask_pii("4242 4242 4242 4242", ["card", "phone"])
    assert counts == {"card": 1}


def test_address_and_name_are_said_to_be_undetectable() -> None:
    assert undetectable(["email", "address", "name"]) == ["address", "name"]
    assert detect_pii("Jane Doe, 12 Main Street", ["address", "name"]) == []


def test_a_level_only_raises_the_floor() -> None:
    ceiling = ContentPolicy(
        injection="warn",
        pii=PiiGuard(mode="mask", types=["email"]),
        moderation=ModerationGuard(mode="warn", categories=["hate"], threshold=0.6),
        grounding=GroundingGuard(mode="warn", min_score=0.4),
    )
    agent = ContentPolicy(
        injection="ignore",
        pii=PiiGuard(mode="off", types=["iban"]),
        moderation=ModerationGuard(mode="block", categories=["violence"], threshold=0.8),
        denied_topics=DeniedTopicsGuard(mode="block", topics=["pricing"]),
        grounding=GroundingGuard(mode="off", min_score=0.9),
    )
    merged = merge_content(ceiling, None, agent)
    assert merged.injection == "warn"
    assert merged.pii is not None and (merged.pii.mode, merged.pii.types) == ("mask", ["email", "iban"])
    assert merged.moderation is not None
    assert (merged.moderation.mode, merged.moderation.categories, merged.moderation.threshold) == (
        "block",
        ["hate", "violence"],
        0.6,
    )
    assert merged.denied_topics is not None and merged.denied_topics.topics == ["pricing"]
    assert merged.grounding is not None and (merged.grounding.mode, merged.grounding.min_score) == (
        "warn",
        0.9,
    )
    assert merge_content(None, None) == ContentPolicy()


def test_grounding_is_the_share_of_words_a_passage_holds() -> None:
    passages = ["The refund window is thirty days after delivery."]
    assert grounding_score("The refund window is thirty days.", passages) == 1.0
    low = grounding_score("Refunds take forever because accounting hates customers.", passages)
    assert low is not None and low < 0.3
    assert grounding_score("ok 12", passages) is None


# ── run_checks ─────────────────────────────────────────────────────────────────────────────────


class _Judge:
    def __init__(self, verdict: Verdict | None = None) -> None:
        self.verdict = verdict

    async def judge(
        self, text: str, *, categories: list[str], threshold: float, topics: list[str]
    ) -> Verdict:
        if self.verdict is None:
            raise JudgeUnavailable("down")
        return self.verdict


def _run(
    policy: ContentPolicy, text: str, judge: ContentJudge | None, passages: list[str] | None = None
) -> Outcome:
    return asyncio.run(run_checks(policy, text, judge=judge, passages=passages))


def test_pii_mask_rewrites_and_block_stops() -> None:
    masking = ContentPolicy(pii=PiiGuard(mode="mask", types=["email", "name"]))
    out = _run(masking, "mail jane@example.com", None)
    assert out.text == "mail [PII:email]" and not out.blocked
    assert out.checks[0].outcome == "masked" and out.checks[0].detail["not_detected"] == ["name"]
    blocking = ContentPolicy(pii=PiiGuard(mode="block", types=["email"]))
    assert _run(blocking, "mail jane@example.com", None).blocked
    assert _run(blocking, "nothing here", None).checks[0].outcome == "ok"


def test_the_judge_blocks_or_warns_on_what_it_finds() -> None:
    policy = ContentPolicy(
        moderation=ModerationGuard(mode="block", categories=["hate"]),
        denied_topics=DeniedTopicsGuard(mode="warn", topics=["pricing"]),
    )
    found = _run(policy, "x", _Judge(Verdict(categories=("hate",), topics=("pricing",))))
    assert [(c.guard, c.outcome) for c in found.checks] == [
        ("moderation", "blocked"),
        ("denied_topics", "warned"),
    ]
    clean = _run(policy, "x", _Judge(Verdict()))
    assert [c.outcome for c in clean.checks] == ["ok", "ok"] and not clean.noteworthy


def test_without_a_judge_block_fails_closed_and_warn_fails_open_and_both_say_so() -> None:
    policy = ContentPolicy(
        moderation=ModerationGuard(mode="block", categories=["hate"]),
        denied_topics=DeniedTopicsGuard(mode="warn", topics=["pricing"]),
    )
    for judge in (None, _Judge(None)):
        out = _run(policy, "x", judge)
        assert [(c.guard, c.outcome) for c in out.checks] == [
            ("moderation", "blocked"),
            ("denied_topics", "warned"),
        ]
        assert "judge_unavailable" in out.checks[0].detail and out.blocked


def test_grounding_needs_passages_to_be_asked_for() -> None:
    policy = ContentPolicy(grounding=GroundingGuard(mode="block", min_score=0.6))
    answer = "Refunds take forever because accounting hates customers."
    assert _run(policy, answer, None, passages=None).checks == ()
    assert _run(policy, answer, None, passages=["The refund window is thirty days."]).blocked
    assert not _run(
        policy, "The refund window is thirty days.", None, passages=["The refund window is thirty days."]
    ).blocked
    warned = _run(
        ContentPolicy(grounding=GroundingGuard(mode="warn", min_score=0.6)), answer, None, passages=[]
    )
    assert warned.checks[0].outcome == "warned" and not warned.blocked


_JUDGED = ContentPolicy(
    moderation=ModerationGuard(mode="warn", categories=["hate"]),
    denied_topics=DeniedTopicsGuard(mode="block", topics=["Our pricing"]),
)


@pytest.mark.parametrize(
    ("env", "missing"),
    [
        ({}, ["moderation", "denied_topics"]),
        ({"TRANIBOR_CONTENT_JUDGE": "off"}, ["moderation", "denied_topics"]),
        ({"TRANIBOR_CONTENT_JUDGE": "http"}, ["moderation", "denied_topics"]),  # no address: nothing to call
        ({"TRANIBOR_CONTENT_JUDGE": "fake"}, ["moderation", "denied_topics"]),  # a fake only under the fakes
        ({"TRANIBOR_CONTENT_JUDGE": "http", "TRANIBOR_CONTENT_JUDGE_URL": "http://judge"}, []),
        ({"TRANIBOR_CONTENT_JUDGE": "fake", "TRANIBOR_FAKES": "1"}, []),
    ],
)
def test_a_check_that_needs_a_judge_is_named_when_there_is_none(
    env: dict[str, str], missing: list[str]
) -> None:
    assert unjudged(_JUDGED, env) == missing


def test_a_policy_that_asks_nothing_of_a_judge_needs_none() -> None:
    quiet = ContentPolicy(
        pii=PiiGuard(mode="block", types=["email"]),
        moderation=ModerationGuard(mode="off", categories=["hate"]),
        denied_topics=DeniedTopicsGuard(mode="block", topics=[]),
    )
    assert unjudged(quiet, {}) == [] and unjudged(None, {}) == []

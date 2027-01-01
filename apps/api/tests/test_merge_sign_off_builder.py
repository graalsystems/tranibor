"""The trailer builder of the merge sign-off (TRANIBOR-3): dedupe, order, cap, injection, Unicode."""

from __future__ import annotations

import pytest
from tranibor_api.services.merge_sign_off import (
    MAX_APPROVERS,
    Approver,
    SignOffRefusedError,
    build_trailers,
    compose_message,
    identity_problem,
)


def _a(n: int, name: str | None = None, email: str | None = None) -> Approver:
    return Approver(f"u{n}", f"user{n}", name or f"P {n}", email or f"p{n}@git.example")


def test_the_order_given_is_kept_and_a_repeated_identity_signs_once() -> None:
    lines = build_trailers([_a(2), _a(1), _a(2)])
    assert lines == ["Signed-off-by: P 2 <p2@git.example>", "Signed-off-by: P 1 <p1@git.example>"]


def test_the_same_address_under_two_names_gives_two_lines() -> None:
    lines = build_trailers([_a(1, "Ana", "a@git.example"), _a(2, "Ana B", "a@git.example")])
    assert len(lines) == 2


def test_more_than_the_cap_refuses() -> None:
    assert len(build_trailers([_a(i) for i in range(MAX_APPROVERS)])) == MAX_APPROVERS
    with pytest.raises(SignOffRefusedError, match="at most"):
        build_trailers([_a(i) for i in range(MAX_APPROVERS + 1)])


@pytest.mark.parametrize("name", ["Ana\nSigned-off-by: Eve <e@x.io>", "A <b>", "Ana B", "Ana\x00"])
def test_a_name_that_could_forge_a_trailer_is_refused(name: str) -> None:
    with pytest.raises(SignOffRefusedError):
        build_trailers([_a(1, name=name)])


def test_an_address_with_a_newline_or_brackets_is_refused() -> None:
    for email in ("a@x.io\nCo-authored-by: E <e@x.io>", "<a@x.io>", "a b@x.io"):
        assert identity_problem("Ana", email) is not None


def test_no_declared_identity_refuses_naming_the_person_and_the_place() -> None:
    with pytest.raises(SignOffRefusedError, match=r"user7.*profile"):
        build_trailers([Approver("u7", "user7", None, None)])


def test_unicode_names_pass_and_an_overlong_one_does_not() -> None:
    assert build_trailers([_a(1, "Zoë Łukasz 李", "z@git.example")]) == [
        "Signed-off-by: Zoë Łukasz 李 <z@git.example>"
    ]
    assert identity_problem("x" * 201, "a@git.example") is not None


def test_the_message_is_the_forge_one_then_a_blank_line_then_the_lines() -> None:
    msg = compose_message("T (#3)", "Co-authored-by: C <c@x.io>", ["Signed-off-by: A <a@x.io>"])
    assert msg == "T (#3)\n\nCo-authored-by: C <c@x.io>\n\nSigned-off-by: A <a@x.io>"

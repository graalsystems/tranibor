"""The name of a run's object: one function for every executor, and what it promises (ADR TRANIBOR-14)."""

from __future__ import annotations

import re
from itertools import combinations

import pytest
from tranibor_adapters.executor.run_name import run_name

WORK_ITEM = "0a1b2c3d-4e5f-6789-abcd-ef0123456789"
PAIRS = [("run-", 63), ("run-", 32), ("docker-run-", 60)]
DNS_LABEL = re.compile(r"^[a-z]([-a-z0-9]*[a-z0-9])?$")


@pytest.mark.parametrize(("prefix", "limit"), PAIRS)
@pytest.mark.parametrize(
    "run_id",
    [
        "a",
        "r-1",
        "A-1",
        "a_b-1",
        "a--b",
        "-lead-",
        "_",
        "x" * 300,
        "X_" * 150,
        f"{WORK_ITEM}-t-check-corrected-spec-1",
        "a" * 59,
        "a" * 60,
        "a" * 63,
        "a" * 64,
    ],
)
def test_a_name_is_a_short_valid_dns_label_and_stable(run_id: str, prefix: str, limit: int) -> None:
    name = run_name(run_id, prefix=prefix, limit=limit)
    assert len(name) <= limit
    assert DNS_LABEL.match(name)
    assert "--" not in name
    assert name == run_name(run_id, prefix=prefix, limit=limit)


@pytest.mark.parametrize(("prefix", "limit"), PAIRS)
@pytest.mark.parametrize(
    "ids",
    [
        [f"{WORK_ITEM}-t-check-corrected-spec-1", f"{WORK_ITEM}-t-check-corrected-spec-2"],
        [f"{WORK_ITEM}-{'t' * 40}-a-1", f"{WORK_ITEM}-{'t' * 40}-b-1"],
        ["A-1", "a-1"],
        ["a_b-1", "a-b-1"],
        ["a_-b", "a--b"],
    ],
)
def test_two_run_ids_never_share_a_name(ids: list[str], prefix: str, limit: int) -> None:
    names = [run_name(run_id, prefix=prefix, limit=limit) for run_id in ids]
    assert all(a != b for a, b in combinations(names, 2))


def test_a_plain_id_that_fits_keeps_its_name() -> None:
    fits = "a" * 59
    assert run_name(fits, prefix="run-", limit=63) == f"run-{fits}"
    edge = "a" * 59
    assert len("run-" + edge) == 63
    assert run_name(edge, prefix="run-", limit=63) == "run-" + edge


def test_an_id_one_character_too_long_takes_the_digest_form() -> None:
    name = run_name("a" * 60, prefix="run-", limit=63)
    assert name != "run-" + "a" * 60 and len(name) == 63


@pytest.mark.parametrize("run_id", ["a--b", "a_b", "Ab"])
def test_an_id_that_is_not_plain_takes_the_digest_form_even_when_it_fits(run_id: str) -> None:
    name = run_name(run_id, prefix="run-", limit=63)
    assert name != f"run-{run_id}".lower() and re.search(r"-[0-9a-f]{12}$", name)


def test_the_name_still_says_which_work_item_it_belongs_to() -> None:
    for attempt in ("1", "2"):
        name = run_name(f"{WORK_ITEM}-t-check-corrected-spec-{attempt}", prefix="run-", limit=63)
        assert name.startswith(f"run-{WORK_ITEM}-") and len(name) <= 63


def test_an_id_with_nothing_to_keep_is_the_prefix_and_the_digest() -> None:
    name = run_name("___", prefix="run-", limit=63)
    assert re.fullmatch(r"run-[0-9a-f]{12}", name)


def test_a_docker_name_with_an_uppercase_id_takes_the_digest_form() -> None:
    from tranibor_adapters.executor.local_docker import NAME_PREFIX

    upper = run_name("R-1", prefix=NAME_PREFIX, limit=60)
    lower = run_name("r-1", prefix=NAME_PREFIX, limit=60)
    assert lower == f"{NAME_PREFIX}r-1"
    assert upper.startswith(f"{NAME_PREFIX}r-1-") and upper != lower and len(upper) <= 60

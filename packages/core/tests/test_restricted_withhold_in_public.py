"""The mark `withhold_in_public` next to the restricted mark (TRANIBOR-21, ADR 0402)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from tranibor_core.restricted import is_marked, pull_request_body_kind, withholds_in_public


def _item(*, restricted: list[str] | None = None, withhold: object = False) -> SimpleNamespace:
    return SimpleNamespace(restricted_knowledge=restricted, withhold_in_public=withhold)


@pytest.mark.parametrize(
    ("restricted", "withhold", "expected"),
    [(None, False, False), (["hr"], False, True), (None, True, True), (["hr"], True, True)],
)
def test_either_mark_withholds_in_public(
    restricted: list[str] | None, withhold: bool, expected: bool
) -> None:
    assert withholds_in_public(_item(restricted=restricted, withhold=withhold)) is expected


def test_the_new_mark_does_not_make_an_item_restricted() -> None:
    """A private member withholds on the restricted mark only: `is_marked` keeps its meaning."""
    assert is_marked(_item(withhold=True)) is False


def test_an_item_without_the_attribute_or_no_item_is_not_withheld() -> None:
    assert withholds_in_public(SimpleNamespace(restricted_knowledge=None)) is False
    assert withholds_in_public(None) is False


@pytest.mark.parametrize("setting", ["short", "full"])
@pytest.mark.parametrize("restricted", [None, ["hr"]])
@pytest.mark.parametrize("withhold", [False, True])
def test_the_body_kind_of_every_combination(
    setting: str, restricted: list[str] | None, withhold: bool
) -> None:
    item = _item(restricted=restricted, withhold=withhold)
    private = pull_request_body_kind(exposed=False, setting=setting, item=item)
    public = pull_request_body_kind(exposed=True, setting=setting, item=item)
    assert private == ("withheld" if restricted else "full"), "the mark alone changes nothing in private"
    assert public == ("withheld" if restricted or withhold else setting)

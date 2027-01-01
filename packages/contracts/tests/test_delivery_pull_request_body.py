"""`delivery.pull_request_body` (TRANIBOR-21, ADR 0402): what a pull request in a public repository carries.

`short` is the default and is not written while it holds; `full` is the project's explicit choice."""

from __future__ import annotations

import pytest
from pydantic import ValidationError
from tranibor_contracts.delivery import ProjectDelivery

REPO = {"url": "https://github.com/acme/api", "default_branch": "main"}


def test_the_default_is_short_and_is_not_serialised() -> None:
    delivery = ProjectDelivery.model_validate({"repo": REPO})
    assert delivery.pull_request_body == "short"
    assert "pull_request_body" not in delivery.model_dump(mode="json")


def test_an_explicit_short_is_not_serialised_either() -> None:
    delivery = ProjectDelivery.model_validate({"repo": REPO, "pull_request_body": "short"})
    assert "pull_request_body" not in delivery.model_dump(mode="json")


def test_full_is_kept_and_round_trips() -> None:
    delivery = ProjectDelivery.model_validate({"repo": REPO, "pull_request_body": "full"})
    dumped = delivery.model_dump(mode="json")
    assert dumped["pull_request_body"] == "full"
    assert ProjectDelivery.model_validate(dumped).pull_request_body == "full"


@pytest.mark.parametrize("value", ["long", "", "FULL", None, True])
def test_any_other_value_is_refused(value: object) -> None:
    with pytest.raises(ValidationError):
        ProjectDelivery.model_validate({"repo": REPO, "pull_request_body": value})

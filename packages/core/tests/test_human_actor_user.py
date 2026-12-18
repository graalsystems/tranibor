# SPDX-License-Identifier: Apache-2.0
"""ADR 0153: a human step addressed to a person — the digest of a group-only workflow does not move,
and the process view says who answers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tranibor_contracts import Workflow
from tranibor_core.dsl.parser import checksum
from tranibor_core.dsl.process import to_process

EXAMPLE = (
    Path(__file__).resolve().parents[2]
    / "contracts"
    / "schemas"
    / "examples"
    / "workflow.default-simple.json"
)

STORED = Path(__file__).parent / "fixtures" / "workflow.stored-with-a-train.json"

#: The digest of the group-only example as the platform pinned it before ADR 0153: work items pinned to
#: it must still find it.
GROUP_ONLY_DIGEST = "sha256:76353f17e89f4debc2ddc8db834f521faacbbb892a0201ef81a1c7f580365e2e"


def _example() -> dict[str, Any]:
    document: dict[str, Any] = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    return document


def _stored() -> dict[str, Any]:
    """That example as it was then: it deployed by the release train, removed since (ADR 0302, S58-30c)."""
    document: dict[str, Any] = json.loads(STORED.read_text(encoding="utf-8"))
    assert [t["id"] for t in document["transitions"] if t.get("via") == "release_train"] == ["t-deploy"]
    return document


def test_the_digest_of_a_group_only_workflow_does_not_move() -> None:
    assert checksum(Workflow.model_validate(_stored())) == GROUP_ONLY_DIGEST


def test_the_digest_does_not_move_with_the_name_of_the_api_version() -> None:
    """ADR 0226: `tranibor/v1` and `choregos/v1` are one document; a pin made before the rename holds."""
    document = _stored()
    assert document["apiVersion"] == "tranibor/v1", "the example is written with the new name"
    former = {**document, "apiVersion": "choregos/v1"}
    assert Workflow.model_validate(former).apiVersion == "choregos/v1", "read as it was written"
    assert checksum(Workflow.model_validate(former)) == GROUP_ONLY_DIGEST
    assert checksum(former) == checksum(document)
    assert Workflow.model_validate({k: v for k, v in document.items() if k != "apiVersion"}).apiVersion == (
        "tranibor/v1"
    ), "a new document is written with the new name"


def test_the_process_view_says_the_person_is_asked_first() -> None:
    document = _example()
    document["actors"]["owner"] = {"type": "human", "user": "lea@northwind.dev", "group": "product-owners"}
    workflow = Workflow.model_validate(document)
    steps = [s for s in to_process(workflow) if s["actor"] == "owner"]
    assert steps and steps[0]["user"] == "lea@northwind.dev"
    assert "`lea@northwind.dev`, then a person of group `product-owners`" in steps[0]["who"]

    document["actors"]["owner"] = {"type": "human", "user": "lea@northwind.dev"}
    alone = [s for s in to_process(Workflow.model_validate(document)) if s["actor"] == "owner"]
    assert alone[0]["who"] == "`lea@northwind.dev`" and alone[0]["group"] is None

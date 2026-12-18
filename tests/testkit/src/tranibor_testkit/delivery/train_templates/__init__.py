# SPDX-License-Identifier: Apache-2.0
"""`default-simple` (version 2) and `advanced` (version 4) as they shipped until S58-29, when the templates
left the release train (ADR 0302). A project born from them keeps their stored versions, which the tests of
what is left of the train drive: `train_templates` puts them back in front of the shipped ones, the way a
deployment overrides a template (`TRANIBOR_WORKFLOW_TEMPLATES_DIR`)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio

DIRECTORY = Path(__file__).parent


def train_template(name: str) -> str:
    """The YAML of a former template, `default-simple` or `advanced`."""
    return (DIRECTORY / f"{name}.yaml").read_text(encoding="utf-8")


def stored_train_policy() -> dict[str, Any]:
    """The `release_train` section a policy stored before S58-30c carries, environment by environment."""
    import yaml

    document = yaml.safe_load((DIRECTORY / "release_train.policy.yaml").read_text(encoding="utf-8"))
    return dict(document)


@pytest_asyncio.fixture
async def train_policy(setup: Any) -> None:
    """The project's active policy was stored with its release trains."""
    import copy

    from sqlalchemy import select
    from tranibor_api.db.models import PolicyDef
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = (
            await session.execute(
                select(PolicyDef).where(
                    PolicyDef.project_id == setup.project_id, PolicyDef.is_active.is_(True)
                )
            )
        ).scalar_one()
        document = copy.deepcopy(row.json_doc)
        document.setdefault("delivery", {})["release_train"] = stored_train_policy()
        row.json_doc = document


def _accept_trains(monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_core.dsl import validator

    monkeypatch.setattr(validator, "RETIRED_CARRIERS", frozenset())


@pytest.fixture
def trains_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    """A workflow that takes a release train is published in this test, as it was before S58-30b: what the
    train does for the versions already stored is tested until its code goes."""
    _accept_trains(monkeypatch)


@pytest.fixture
def train_templates(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """New projects get the templates that take a release train, for this test."""
    from tranibor_core.dsl import forget_templates

    _accept_trains(monkeypatch)

    monkeypatch.setenv("TRANIBOR_WORKFLOW_TEMPLATES_DIR", str(DIRECTORY))
    forget_templates()
    yield
    forget_templates()


__all__ = [
    "DIRECTORY",
    "stored_train_policy",
    "train_policy",
    "train_template",
    "train_templates",
    "trains_accepted",
]

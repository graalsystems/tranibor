"""What the orchestrator's git activities read of a work item's scope (S58-07, ADR 0275)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from temporalio.exceptions import ApplicationError
from tranibor_contracts import ProjectConfig
from tranibor_orchestrator.activities.repositories import fix, scope_of, scope_or_none, target_of


def _bundle(**delivery: Any) -> SimpleNamespace:
    others = [
        {"name": "diamctl", "url": "https://github.com/acme/diamctl.git"},
        {"name": "docs", "url": "https://github.com/acme/docs.git", "access": "read"},
    ]
    config = ProjectConfig.model_validate(
        {
            "slug": "platform",
            "org": "acme",
            "delivery": {"repo": {"url": "https://github.com/acme/infra.git"}, "repositories": others}
            | delivery,
        }
    )
    return SimpleNamespace(config=config)


def _item(fields: dict[str, Any] | None = None, documents: dict[str, Any] | None = None) -> SimpleNamespace:
    return SimpleNamespace(fields=fields or {}, documents=documents or {})


def test_the_scope_of_a_work_item_is_every_repository_by_default_read_only_ones_included() -> None:
    members = scope_of(_bundle(), _item())
    assert [(m.name, m.access) for m in members] == [
        ("infra", "write"),
        ("diamctl", "write"),
        ("docs", "read"),
    ]
    assert [m.name for m in scope_of(_bundle(work_item_scope="primary"), _item())] == ["infra"]


def test_an_unknown_member_is_refused_non_retryable() -> None:
    with pytest.raises(ApplicationError) as refused:
        scope_of(_bundle(), _item({"repository": ["diamctl", "diamclt"]}))
    assert refused.value.type == "RepositoryRefused" and refused.value.non_retryable
    assert "`diamclt` is not a repository" in str(refused.value)
    assert scope_or_none(_bundle(), _item({"repository": ["diamclt"]})) is None


def test_fix_records_the_whole_scope_at_the_first_git_activity() -> None:
    bundle, item = _bundle(), _item()
    lead = target_of(bundle, item)
    assert lead is not None and lead.name == "infra"
    fix(bundle, item, lead)
    assert item.documents == {"repository_fixed": ["infra", "diamctl", "docs"]}
    fix(bundle, item, lead)
    assert item.documents == {"repository_fixed": ["infra", "diamctl", "docs"]}, "fixed once"


def test_fix_keeps_a_work_item_fixed_to_one_repository_and_widens_on_its_field() -> None:
    bundle, item = _bundle(), _item(documents={"repository_fixed": "infra"})
    lead = target_of(bundle, item)
    assert lead is not None
    fix(bundle, item, lead)
    assert item.documents == {"repository_fixed": "infra"}, "the project gained repositories: it keeps one"
    item.fields = {"repository": ["infra", "diamctl"]}
    fix(bundle, item, lead)
    assert item.documents == {"repository_fixed": ["infra", "diamctl"]}, "widening is allowed"


def test_fix_on_a_project_with_one_repository_records_nothing() -> None:
    config = ProjectConfig.model_validate(
        {
            "slug": "billing",
            "org": "acme",
            "delivery": {"repo": {"url": "https://github.com/acme/billing.git"}},
        }
    )
    bundle, item = SimpleNamespace(config=config), _item()
    (only,) = scope_of(bundle, item)
    assert only == target_of(bundle, item)
    fix(bundle, item, only)
    assert item.documents == {}


def test_each_member_carries_the_lfs_files_its_repository_fetches() -> None:
    """`lfs_fetch` (#3254) goes from a repository of the project to the stage input of each member that
    names it; a repository without it sends none, and the stage input writes no key."""
    from tranibor_orchestrator.activities.repositories import stage_delivery

    config = ProjectConfig.model_validate(
        {
            "slug": "platform",
            "org": "acme",
            "delivery": {
                "repo": {"url": "https://github.com/acme/infra.git", "lfs_fetch": ["models/*.onnx"]},
                "repositories": [{"name": "diamctl", "url": "https://github.com/acme/diamctl.git"}],
            },
        }
    )
    bundle = SimpleNamespace(config=config)
    delivery = stage_delivery(config, "acme/platform#1", scope_of(bundle, _item()), clones=True)
    assert delivery is not None and delivery.repo is not None and delivery.repositories is not None
    assert delivery.repo.lfs_fetch == ["models/*.onnx"]
    assert [m.lfs_fetch for m in delivery.repositories] == [["models/*.onnx"], None]
    assert "lfs_fetch" not in delivery.repositories[1].model_dump()

"""The repositories a work item changes (S58-07, ADR 0275): its scope, how it is fixed, what narrows it."""

from __future__ import annotations

from typing import Any

import pytest
from tranibor_contracts import ProjectConfig
from tranibor_core.repositories import (
    FIXED_KEY,
    RepositoryRefusedError,
    Target,
    fixed,
    fixed_scope,
    fixing_scope,
    narrowing_removes,
    scope,
    target,
    unknown,
)


def _project(
    *, others: int = 2, work_item_scope: str | None = None, read: str | None = None
) -> ProjectConfig:
    """`platform`: its primary `infra`, then `diamctl`, `fondation`, then `extra-3`... up to `others`."""
    names = ["diamctl", "fondation", *(f"extra-{n}" for n in range(3, others + 1))][:others]
    delivery: dict[str, Any] = {
        "repo": {"url": "https://github.com/acme/infra.git"},
        "repositories": [
            {
                "name": n,
                "url": f"https://github.com/acme/{n}.git",
                **({"access": "read"} if n == read else {}),
            }
            for n in names
        ],
    }
    if work_item_scope is not None:
        delivery["work_item_scope"] = work_item_scope
    return ProjectConfig.model_validate({"slug": "platform", "org": "acme", "delivery": delivery})


PLATFORM = _project()
SINGLE = ProjectConfig.model_validate(
    {"slug": "billing", "org": "acme", "delivery": {"repo": {"url": "https://github.com/acme/billing.git"}}}
)
NONE = ProjectConfig.model_validate({"slug": "hr", "org": "acme"})


def _names(members: list[Target]) -> list[str]:
    return [m.name for m in members]


def test_a_list_of_names_is_the_scope_each_once_its_lead_first() -> None:
    assert _names(scope(PLATFORM, {"repository": ["fondation", "infra", "fondation"]}, {})) == [
        "infra",
        "fondation",
    ], "the primary leads when it is a member; a name written twice counts once"
    assert _names(scope(PLATFORM, {"repository": ["fondation", "diamctl"]}, {})) == ["fondation", "diamctl"]
    lead = target(PLATFORM, {"repository": ["fondation", "diamctl"]}, {})
    assert lead is not None and lead.name == "fondation", "without the primary, the first named leads"
    assert _names(scope(PLATFORM, {"repository": "diamctl"}, {})) == ["diamctl"], "a string: one, as before"


def test_a_work_item_that_names_none_changes_every_repository_by_default() -> None:
    members = scope(PLATFORM, {}, {})
    assert _names(members) == ["infra", "diamctl", "fondation"], "the primary, then declaration order"
    assert members[0].repo is PLATFORM.delivery_section.repo
    found = target(PLATFORM, {}, {})
    assert found is not None and found.name == "infra", "the target stays the primary: the scope's lead"
    assert _names(scope(PLATFORM, {"repository": []}, {})) == ["infra", "diamctl", "fondation"]


def test_a_project_may_keep_its_work_items_on_the_primary() -> None:
    primary = _project(work_item_scope="primary")
    assert _names(scope(primary, {}, {})) == ["infra"]
    assert _names(scope(primary, {"repository": ["diamctl", "fondation"]}, {})) == ["diamctl", "fondation"], (
        "the project's default does not bound what a work item names"
    )


def test_a_work_item_fixed_to_one_repository_keeps_it_when_its_project_gained_others() -> None:
    documents = {FIXED_KEY: "infra"}
    assert _names(scope(PLATFORM, {}, documents)) == ["infra"], "ADR 0275 §1: fixed work items keep theirs"
    assert fixing_scope(PLATFORM, documents, scope(PLATFORM, {}, documents)) is None, "nothing to rewrite"
    assert _names(scope(PLATFORM, {}, {FIXED_KEY: "diamctl"})) == ["diamctl"]
    assert _names(scope(PLATFORM, {}, {FIXED_KEY: ["fondation", "infra"]})) == ["infra", "fondation"]


def test_a_fixed_scope_widens_and_never_narrows_on_its_own() -> None:
    documents = {FIXED_KEY: "diamctl"}
    wider = scope(PLATFORM, {"repository": ["diamctl", "fondation"]}, documents)
    assert _names(wider) == ["diamctl", "fondation"]
    assert fixing_scope(PLATFORM, documents, wider) == {FIXED_KEY: ["diamctl", "fondation"]}
    with pytest.raises(RepositoryRefusedError, match="works on `infra`, `diamctl` since its first step"):
        scope(PLATFORM, {"repository": "infra"}, {FIXED_KEY: ["infra", "diamctl"]})
    assert (
        fixing_scope(PLATFORM, {FIXED_KEY: ["infra", "diamctl"]}, scope(PLATFORM, {}, documents)) is None
    ), "fixing never loses a member"


def test_narrowing_names_the_members_it_removes() -> None:
    assert narrowing_removes(["infra", "diamctl", "fondation"], ["fondation"]) == ["infra", "diamctl"]
    assert narrowing_removes("diamctl", ["diamctl", "fondation"]) == [], "widening removes nothing"
    assert narrowing_removes("diamctl", "infra") == ["diamctl"]
    assert narrowing_removes(None, "infra") == [], "nothing fixed, nothing removed"
    assert narrowing_removes(["infra"], None) == [], "a field that says nothing leaves the fixed scope"


def test_an_unknown_member_is_refused_with_every_unknown_name() -> None:
    why = unknown(PLATFORM, ["diamctl", "diamclt", "fondaton"])
    assert why is not None and "`diamclt`, `fondaton` are not repositories" in why
    assert "`infra`, `diamctl`, `fondation`" in why, "the names the project holds"
    assert unknown(PLATFORM, ["diamctl", "fondation"]) is None
    assert "a list" in str(unknown(PLATFORM, [])), "a list names one repository at least"
    assert "a list" in str(unknown(PLATFORM, ["diamctl", 3]))
    assert "holds no repository" in str(unknown(NONE, ["diamctl"]))
    with pytest.raises(RepositoryRefusedError, match=r"`diamclt` is not a repository"):
        scope(PLATFORM, {"repository": ["diamctl", "diamclt"]}, {})
    with pytest.raises(RepositoryRefusedError, match="holds none"):
        scope(NONE, {"repository": ["diamctl"]}, {})


def test_a_scope_holds_ten_repositories_at_most() -> None:
    big = _project(others=11)
    eleven = big.delivery_section.repository_names()[:11]
    assert "at most 10" in str(unknown(big, eleven))
    assert unknown(big, eleven[:10]) is None
    assert unknown(big, [*eleven[:10], eleven[0]]) is None, "a name written twice counts once"
    assert _names(scope(big, {}, {})) == ["infra"], "beyond the cap, the default `all` reads as `primary`"
    with pytest.raises(ValueError, match="work_item_scope: all` on a project of 12"):
        _project(others=11, work_item_scope="all")
    with pytest.raises(RepositoryRefusedError, match="at most 10"):
        scope(big, {"repository": eleven}, {})
    found = target(big, {}, {})
    assert found is not None and found.name == "infra", "the lead does not depend on the cap"
    assert _names(scope(_project(others=11, work_item_scope="primary"), {}, {})) == ["infra"]


def test_a_project_with_one_repository_is_unchanged() -> None:
    members = scope(SINGLE, {}, {})
    assert len(members) == 1 and members[0].repo is SINGLE.delivery_section.repo
    assert members[0] == target(SINGLE, {}, {}), "the scope is the target, as before"
    assert fixing_scope(SINGLE, {}, members) is None, "one repository: nothing recorded"
    assert scope(SINGLE, {"repository": "billing"}, {}) == members
    assert scope(NONE, {}, {}) == [] and target(NONE, {}, {}) is None


def test_the_scope_is_fixed_as_a_string_for_one_and_a_list_for_several() -> None:
    one = scope(PLATFORM, {"repository": "diamctl"}, {})
    assert fixing_scope(PLATFORM, {"labels": ["a"]}, one) == {"labels": ["a"], FIXED_KEY: "diamctl"}
    every = scope(PLATFORM, {}, {})
    written = fixing_scope(PLATFORM, {}, every)
    assert written == {FIXED_KEY: ["infra", "diamctl", "fondation"]}
    assert fixed_scope(written) == ["infra", "diamctl", "fondation"]
    assert fixed(written) == "infra", "the lead, for a reader of one repository"
    assert fixing_scope(PLATFORM, written, every) is None, "already fixed: nothing to write"
    lead = target(PLATFORM, {}, written)
    assert lead is not None and lead.name == "infra"


def test_a_read_only_member_is_part_of_the_scope() -> None:
    members = scope(_project(read="fondation"), {}, {})
    assert [(m.name, m.access) for m in members] == [
        ("infra", "write"),
        ("diamctl", "write"),
        ("fondation", "read"),
    ]


def test_the_lead_of_a_scope_without_the_primary_is_a_member_it_may_change() -> None:
    """The lead is what a reader of a single repository pushes to (S58-18): never a read-only member."""
    project = _project(read="diamctl")
    assert _names(scope(project, {"repository": ["diamctl", "fondation"]}, {})) == ["fondation", "diamctl"]
    only_read = ProjectConfig.model_validate(
        {
            "slug": "platform",
            "org": "acme",
            "delivery": {
                "repo": {"url": "https://github.com/acme/infra.git"},
                "repositories": [
                    {"name": n, "url": f"https://github.com/acme/{n}.git", "access": "read"}
                    for n in ("a", "b")
                ],
            },
        }
    )
    with pytest.raises(RepositoryRefusedError, match="only read-only repositories"):
        scope(only_read, {"repository": ["a", "b"]}, {})
    assert _names(scope(only_read, {"repository": "a"}, {})) == ["a"], "a scope of one is as before"

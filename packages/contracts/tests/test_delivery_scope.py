"""A work item's scope of several repositories, in the `delivery` sections (ADR 0275, S58-06).

A scope of one is written byte for byte as before: no `repositories` in a stage input or a stage result,
no `access`, `work_item_scope` or `merge_order` in a project that does not set them. A scope of several
lists its members in the stage input, `repo` staying its lead member, and a stage result names the branch
it pushed in each member."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from pydantic import ValidationError
from tranibor_contracts import ProjectConfig, StageInput, StageResult, load_schema
from tranibor_contracts.delivery import (
    MAX_SCOPE,
    ProjectDelivery,
    ResultDelivery,
    StageDelivery,
    repositories_of,
    repository_of,
)

EXAMPLES = Path(__file__).resolve().parents[1] / "schemas" / "examples"
SINGLE = "stage-input.example.json"
MULTI = "stage-input.multi-repository.example.json"
REPO = {"url": "https://github.com/acme/api", "default_branch": "main"}


def _example(name: str) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads((EXAMPLES / name).read_text(encoding="utf-8"))
    return loaded


def _schema(name: str) -> dict[str, Any]:
    node: dict[str, Any] = load_schema(name)["properties"]
    return node


def _member(name: str, **changes: Any) -> dict[str, Any]:
    return {
        "name": name,
        "path": name,
        "url": f"https://github.com/acme/{name}.git",
        "base_branch": "main",
        "work_branch": "work/7",
        **changes,
    }


def _delivery(members: list[dict[str, Any]]) -> dict[str, Any]:
    lead = {k: v for k, v in members[0].items() if k not in {"name", "path", "access", "commands"}}
    return {"repo": lead, "repositories": members}


# --- A scope of one, as before ------------------------------------------------------------------------


def test_a_stage_input_of_one_repository_is_written_as_before() -> None:
    """The single-repository example reads into one member at the root and writes no `repositories`."""
    document = _example(SINGLE)
    model = StageInput.model_validate(document)
    assert model.delivery is not None and model.delivery.repositories is None
    written = model.model_dump(mode="json", by_alias=True)
    assert set(written["delivery"]) == {"repo", "commands"}
    assert written["delivery"]["repo"] == document["delivery"]["repo"]
    assert StageInput.model_validate_json(model.model_dump_json(by_alias=True)) == model
    (member,) = repositories_of(model.delivery)
    assert (member.name, member.path, member.access) == ("billing-api", ".", "write")
    assert repository_of(model) is not None and member.work_branch == repository_of(model).work_branch  # type: ignore[union-attr]


def test_a_stage_without_a_repository_has_no_member() -> None:
    assert repositories_of(None) == []
    assert repositories_of(StageDelivery()) == []


def test_a_stage_result_of_one_repository_is_written_as_before() -> None:
    model = StageResult.model_validate(_example("stage-result.example.json"))
    assert model.artifacts.delivery is not None
    assert set(model.model_dump(mode="json")["artifacts"]["delivery"]) == {"branch", "commits"}


def test_a_project_that_sets_nothing_new_is_written_as_before() -> None:
    config = ProjectConfig.model_validate(
        {
            "slug": "api",
            "org": "acme",
            "delivery": {
                "repo": REPO,
                "repositories": [{"name": "docs", "url": "https://github.com/acme/docs"}],
            },
        }
    )
    section = config.delivery_section
    assert (section.work_item_scope, section.merge_order) == ("all", None)
    assert section.repositories[0].access == "write"
    written = config.model_dump(mode="json")["delivery"]
    assert not {"work_item_scope", "merge_order"} & set(written)
    assert "access" not in written["repositories"][0]


# --- A scope of several ------------------------------------------------------------------------------


def test_the_multi_repository_example_validates_and_lists_its_members() -> None:
    document = _example(MULTI)
    model = StageInput.model_validate(document)
    members = repositories_of(model.delivery)
    assert [(m.name, m.path, m.access) for m in members] == [
        ("billing-api", "billing-api", "write"),
        ("billing-web", "billing-web", "write"),
        ("pricing-rules", "pricing-rules", "read"),
    ]
    lead = repository_of(model)
    assert lead is not None and lead.url == members[0].url, "`repo` stays the lead member"
    written = model.model_dump(mode="json", by_alias=True, exclude_none=True)
    jsonschema.validate(written["delivery"], _schema("stage-input.schema.json")["delivery"])
    assert StageInput.model_validate(written) == model


def test_a_member_carries_the_commands_its_repository_declares() -> None:
    """#2915 (ADR 0275 §3): `ScopeMember.commands`, read by the model and the schema alike, round trips; a
    member without commands writes none; an unknown command is refused by both."""
    web = _member("web", commands={"test": "pnpm test", "lint": None, "typecheck": None})
    section = _delivery([_member("api"), web])
    jsonschema.validate(section, _schema("stage-input.schema.json")["delivery"])
    model = StageDelivery.model_validate(section)
    assert model.repositories is not None
    api_member, web_member = model.repositories
    assert api_member.commands is None and web_member.commands is not None
    assert web_member.commands.test == "pnpm test"
    written = model.model_dump(mode="json")
    assert "commands" not in written["repositories"][0]
    assert written["repositories"][1]["commands"]["test"] == "pnpm test"
    assert StageDelivery.model_validate(written) == model
    unknown = _delivery([_member("api"), _member("web", commands={"build": "make"})])
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(unknown, _schema("stage-input.schema.json")["delivery"])
    with pytest.raises(ValidationError):
        StageDelivery.model_validate(unknown)


def test_a_stage_result_names_the_branch_it_pushed_in_each_member() -> None:
    section = {
        "branch": "work/7",
        "commits": ["a1b2c3d"],
        "repositories": [
            {"name": "api", "branch": "work/7", "head": "a1b2c3d"},
            {"name": "web", "branch": "web/7"},
        ],
    }
    model = ResultDelivery.model_validate(section)
    assert model.repositories is not None and [m.name for m in model.repositories] == ["api", "web"]
    written = model.model_dump(mode="json")
    schema = _schema("stage-result.schema.json")["artifacts"]["properties"]["delivery"]
    jsonschema.validate(written, schema)
    twice = {**section, "repositories": [section["repositories"][0], section["repositories"][0]]}
    with pytest.raises(ValidationError, match="`api` twice"):
        ResultDelivery.model_validate(twice)


def test_a_project_names_its_scope_and_merge_order() -> None:
    config = ProjectConfig.model_validate(
        {
            "slug": "api",
            "org": "acme",
            "delivery": {
                "repo": REPO,
                "repositories": [
                    {"name": "docs", "url": "https://github.com/acme/docs", "access": "read"},
                    {"name": "web", "url": "https://github.com/acme/web"},
                ],
                "work_item_scope": "primary",
                "merge_order": ["web", "api"],
            },
        }
    )
    written = config.model_dump(mode="json", exclude_none=True)["delivery"]
    assert written["work_item_scope"] == "primary" and written["merge_order"] == ["web", "api"]
    assert written["repositories"][0]["access"] == "read" and "access" not in written["repositories"][1]
    jsonschema.validate(written, load_schema("project.schema.json")["properties"]["delivery"])
    assert ProjectConfig.model_validate({"slug": "api", "org": "acme", "delivery": written}) == config


# --- What is refused ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("order", "message"),
    [
        (["web", "infra"], r"names `infra`, which the project does not hold"),
        (["web", "web"], r"names `web` twice"),
    ],
)
def test_a_merge_order_names_each_repository_of_the_project_once(order: list[str], message: str) -> None:
    section = {
        "repo": REPO,
        "repositories": [{"name": "web", "url": "https://github.com/acme/web"}],
        "merge_order": order,
    }
    with pytest.raises(ValidationError, match=message):
        ProjectDelivery.model_validate(section)
    if len(set(order)) < len(order):
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(section, load_schema("project.schema.json")["properties"]["delivery"])


def test_a_merge_order_without_a_repository_is_refused() -> None:
    with pytest.raises(ValidationError, match="its repositories: none"):
        ProjectDelivery.model_validate({"merge_order": ["api"]})


def _refused(section: dict[str, Any], message: str, *, by_schema: bool = True) -> None:
    with pytest.raises(ValidationError, match=message):
        StageDelivery.model_validate(section)
    if by_schema:
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(section, _schema("stage-input.schema.json")["delivery"])


def test_a_scope_lists_a_member_once() -> None:
    _refused(_delivery([_member("api"), _member("api", path="api-2")]), "names `api` twice", by_schema=False)
    same_url = _member("web", url="https://github.com/acme/api")
    _refused(_delivery([_member("api"), same_url]), "one repository twice", by_schema=False)
    _refused(_delivery([_member("api"), _member("web", path="api")]), "cloned into `api`", by_schema=False)


def test_a_scope_holds_at_most_ten_members() -> None:
    members = [_member(f"repo-{i}") for i in range(MAX_SCOPE + 1)]
    _refused(_delivery(members), "at most 10")
    StageDelivery.model_validate(_delivery(members[:MAX_SCOPE]))


def test_a_scope_of_one_is_not_written_as_a_list() -> None:
    _refused(_delivery([_member("api")]), "at least 2")


def test_a_scope_s_lead_is_one_of_its_members() -> None:
    section = _delivery([_member("api"), _member("web")])
    _refused({"repositories": section["repositories"]}, "without `delivery.repo`")
    stranger = copy.deepcopy(section)
    stranger["repo"]["url"] = "https://github.com/acme/other.git"
    _refused(stranger, "not a member", by_schema=False)


def test_a_member_of_several_is_cloned_into_its_own_directory() -> None:
    _refused(_delivery([_member("api", path="."), _member("web")]), "never `.`")
    _refused(_delivery([_member("api", path="../api"), _member("web")]), "path")


def test_a_member_of_several_is_cloned_into_the_directory_of_its_name() -> None:
    """Allowed paths, diffs and gates read `<name>/...`: two members swapping directories would put a write
    rule of one in the other's tree (S58-18, review of #2913)."""
    swapped = _delivery([_member("api", path="web"), _member("web", path="api", access="read")])
    _refused(swapped, "not cloned into the directory of its name", by_schema=False)


def test_a_scope_s_lead_is_a_member_the_work_item_may_change() -> None:
    """`repo` is what a reader of a single repository pushes to: never a read-only member (S58-18)."""
    _refused(_delivery([_member("docs", access="read"), _member("web")]), "read-only", by_schema=False)
    StageDelivery.model_validate(_delivery([_member("web"), _member("docs", access="read")]))


def test_the_schema_refuses_a_null_lead_beside_a_scope() -> None:
    section = _delivery([_member("api"), _member("web")])
    _refused({**section, "repo": None}, "without `delivery.repo`")


def _project_of(count: int, **delivery: Any) -> dict[str, Any]:
    others = [{"name": f"repo-{i}", "url": f"https://github.com/acme/repo-{i}"} for i in range(count - 1)]
    return {"repo": REPO, "repositories": others, **delivery}


def test_a_project_of_more_than_ten_repositories_works_on_its_primary_unless_told() -> None:
    """The default `all` would give every work item a scope over the cap (S58-18): a project that leaves
    `work_item_scope` out works on its primary alone; one that sets `all` there is refused."""
    large = ProjectDelivery.model_validate(_project_of(MAX_SCOPE + 1))
    assert large.effective_work_item_scope == "primary"
    assert "work_item_scope" not in large.model_dump(mode="json")
    assert ProjectDelivery.model_validate(_project_of(MAX_SCOPE)).effective_work_item_scope == "all"
    with pytest.raises(ValidationError, match="work_item_scope: all` on a project of 11"):
        ProjectDelivery.model_validate(_project_of(MAX_SCOPE + 1, work_item_scope="all"))
    told = ProjectDelivery.model_validate(_project_of(MAX_SCOPE + 1, work_item_scope="primary"))
    assert told.effective_work_item_scope == "primary"

"""The merge with a commit message (TRANIBOR-3): what the GitHub connector sends, what the others refuse."""

from __future__ import annotations

import pytest
from tranibor_adapters.errors import ConfigurationError
from tranibor_adapters.fakes.wire import Wire
from tranibor_adapters.github.client import GitHubClient
from tranibor_core.domain import PrRef
from tranibor_software_delivery.connectors.base import MergeMessageRefusedError
from tranibor_software_delivery.connectors.scm.github import GitHubScm
from tranibor_software_delivery.connectors.specs import SPECS

API = "https://api.github.test"
REPO = "northwind/billing"
SHA = "a" * 40
SIGNED = "fix: credits (#8)\n\nSigned-off-by: Ana B <ana@git.example>"
REF = PrRef(repo=REPO, number=8)


def scm(wire: Wire, **kwargs: object) -> GitHubScm:
    client = GitHubClient(token="t", base_url=API, graphql_url=f"{API}/graphql", client=wire.client())
    return GitHubScm(client, default_repo=REPO, **kwargs)  # type: ignore[arg-type]


def direct_wire() -> Wire:
    return Wire(
        {
            ("GET", f"/repos/{REPO}/pulls/8"): (200, {"node_id": "PR_x", "head": {"sha": SHA}}),
            ("PUT", f"/repos/{REPO}/pulls/8/merge"): (200, {}),
        }
    )


def check(kind: str, type_name: str, config: dict[str, object]) -> None:
    check_config = SPECS[(kind, type_name)].check_config
    if check_config is not None:
        check_config(config)


async def test_off_the_direct_merge_is_exactly_what_it_was() -> None:
    wire = direct_wire()
    await scm(wire, use_merge_queue=False).enqueue_merge(REF, SHA)
    assert wire.body(-1) == {"merge_method": "squash", "sha": SHA}


@pytest.mark.parametrize("method", ["SQUASH", "MERGE"])
async def test_on_the_direct_merge_carries_the_message(method: str) -> None:
    wire = direct_wire()
    await scm(wire, use_merge_queue=False, merge_method=method, sign_off_merge=True).enqueue_merge(
        REF, SHA, message=SIGNED
    )
    assert wire.body(-1) == {
        "merge_method": method.lower(),
        "sha": SHA,
        "commit_title": "fix: credits (#8)",
        "commit_message": "Signed-off-by: Ana B <ana@git.example>",
    }


async def test_on_with_no_message_the_connector_refuses_to_merge_unsigned() -> None:
    wire = direct_wire()
    with pytest.raises(MergeMessageRefusedError, match="unsigned"):
        await scm(wire, use_merge_queue=False, sign_off_merge=True).enqueue_merge(REF, SHA)
    assert wire.sent("PUT") == [] and wire.sent("POST") == []


async def test_a_rebase_and_the_merge_queue_refuse_a_message() -> None:
    for kwargs in ({"use_merge_queue": False, "merge_method": "REBASE"}, {"use_merge_queue": True}):
        wire = direct_wire()
        with pytest.raises(MergeMessageRefusedError):
            await scm(wire, sign_off_merge=True, **kwargs).enqueue_merge(REF, SHA, message=SIGNED)
        assert wire.sent("PUT") == [] and wire.sent("POST") == []


async def test_the_forge_message_is_the_title_the_number_and_the_co_authors() -> None:
    wire = Wire(
        {
            ("GET", f"/repos/{REPO}/pulls/8"): (200, {"title": "fix: credits", "head": {"ref": "b"}}),
            ("GET", f"/repos/{REPO}/pulls/8/commits"): (
                200,
                [
                    {"commit": {"message": "x\n\nCo-authored-by: Cy <cy@x.test>"}},
                    {"commit": {"message": "y\n\nCo-authored-by: Cy <cy@x.test>"}},
                ],
            ),
        }
    )
    assert await scm(wire).merge_message_base(REF) == ("fix: credits (#8)", "Co-authored-by: Cy <cy@x.test>")


async def test_a_merge_commit_headline_names_the_head_repository_owner_on_a_fork() -> None:
    head = {"ref": "fix-credits", "label": "forker:fix-credits", "repo": {"owner": {"login": "forker"}}}
    wire = Wire(
        {
            ("GET", f"/repos/{REPO}/pulls/8"): (200, {"title": "fix: credits", "head": head}),
            ("GET", f"/repos/{REPO}/pulls/8/commits"): (200, []),
        }
    )
    headline, body = await scm(wire, merge_method="MERGE").merge_message_base(REF)
    assert headline == "Merge pull request #8 from forker/fix-credits"
    assert body == "fix: credits"


def test_the_option_is_off_by_default() -> None:
    props = SPECS[("scm", "github")].config_schema["properties"]
    assert props["sign_off_merge"]["default"] is False


def test_saving_the_option_on_github_needs_no_queue_and_no_rebase() -> None:
    check("scm", "github", {"sign_off_merge": True, "merge_queue": False})
    check("scm", "github", {"merge_queue": True})  # off: today's configuration is accepted
    with pytest.raises(ConfigurationError, match="merge_queue"):
        check("scm", "github", {"sign_off_merge": True})
    with pytest.raises(ConfigurationError, match="rebase"):
        check("scm", "github", {"sign_off_merge": True, "merge_queue": False, "merge_method": "REBASE"})


@pytest.mark.parametrize("type_name", ["gitlab", "azure-repos"])
def test_the_other_connectors_refuse_the_option(type_name: str) -> None:
    with pytest.raises(ConfigurationError, match="sign_off_merge"):
        check("scm", type_name, {"sign_off_merge": True})


@pytest.mark.parametrize("module,name", [("gitlab", "GitLabScm"), ("azure_repos", "AzureReposScm")])
async def test_a_merge_with_a_message_reaching_the_other_connectors_raises(module: str, name: str) -> None:
    import importlib

    cls = getattr(importlib.import_module(f"tranibor_software_delivery.connectors.scm.{module}"), name)
    with pytest.raises(MergeMessageRefusedError, match="merge_sign_off"):
        await cls.enqueue_merge(object.__new__(cls), REF, SHA, message=SIGNED)

"""A forge's issue carries its assignees' stable ids and their instance (S89-78, ADR 0247 §8, ADR 0161 §1-2).

GitHub and GitLab name an assignee by a login, shown and never matched, and by a numeric user id of one
instance, which a member's verified linked account may name. The issue mappings (`fetch_item`) and the
webhook parsers carry the ids in the tracker's order and the instance they belong to: github.com or a GitHub
Enterprise Server by its API address, a GitLab under its relative URL root. A Forgejo tracker plugin's item
names them itself (`assignee_ids`, `assignee_forge`). Jira and Azure Boards name no forge.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

import httpx
import pytest
from tranibor_adapters.fakes.plugin_tracker import FakePluginTrackerServer
from tranibor_adapters.github.client import GitHubClient
from tranibor_adapters.http import RestClient
from tranibor_adapters.plugin_servers import PluginServerClient
from tranibor_adapters.tracker.assignees import github_instance, ids_of, instance_of_page
from tranibor_adapters.tracker.github import GitHubTracker
from tranibor_adapters.tracker.github_events import parse_github_event
from tranibor_adapters.tracker.gitlab import GitLabTracker
from tranibor_adapters.tracker.gitlab_events import parse_gitlab_event
from tranibor_adapters.tracker.plugin import PluginTracker
from tranibor_core.domain import ForgeInstance

from ._transport import Wire

REPO = "northwind/billing"
PROJECT = "northwind/billing-api"
PEOPLE = [{"login": "marie", "id": 583231}, {"login": "paul"}, {"login": "marie-bis", "id": "77"}]


@pytest.mark.parametrize(
    ("api_url", "instance"),
    [
        ("https://api.github.com", "https://github.com"),
        ("https://api.github.com/", "https://github.com"),
        ("https://GHES.northwind.example/api/v3", "https://ghes.northwind.example"),
    ],
)
async def test_a_github_issue_carries_its_assignees_numeric_ids_and_its_instance(
    api_url: str, instance: str
) -> None:
    prefix = urlsplit(api_url).path.rstrip("/")
    wire = Wire(
        {
            ("GET", f"{prefix}/repos/{REPO}/issues/12"): (
                200,
                {"title": "Credit notes", "assignees": PEOPLE},
            ),
            ("GET", f"{prefix}/repos/{REPO}/issues/12/comments"): (200, []),
        }
    )
    client = GitHubClient(token="t", base_url=api_url, client=wire.client())
    item = await GitHubTracker(client, REPO).fetch_item(f"{REPO}#12")

    assert item.assignees == ["marie", "paul", "marie-bis"], "the logins are shown as they were"
    assert item.assignee_ids == ["583231", "77"], "only ids are matched; a login alone is none"
    assert item.assignee_forge == ForgeInstance(provider="github", base_url=instance)


def test_a_github_issue_event_carries_the_ids_and_says_when_the_assignees_changed() -> None:
    repository = {"full_name": REPO, "html_url": f"https://github.com/{REPO}"}
    issue = {"number": 3, "title": "t", "assignees": PEOPLE}
    for action, changed in (("opened", False), ("labeled", False), ("assigned", True), ("unassigned", True)):
        payload = {"action": action, "repository": repository, "issue": issue, "label": {"name": "x"}}
        [event] = parse_github_event("issues", f"d-{action}", payload)
        assert event.payload["assignee_ids"] == ["583231", "77"]
        assert event.payload["assignee_forge"] == {"provider": "github", "base_url": "https://github.com"}
        assert event.payload["assignees_changed"] is changed, action
    [unplaced] = parse_github_event(
        "issues", "d-x", {"action": "assigned", "repository": {"full_name": REPO}}
    )
    assert unplaced.payload["assignee_forge"] is None, "no instance read: no forge, so nothing is matched"


async def test_a_gitlab_issue_carries_its_assignees_numeric_ids_on_its_instance() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/notes"):
            return httpx.Response(200, json=[])
        return httpx.Response(
            200,
            json={
                "iid": 12,
                "title": "Avoirs",
                "assignees": [{"username": "marie", "id": 42}, {"username": "x"}],
            },
        )

    client = RestClient(
        "https://tools.northwind.example/gitlab/",
        headers={"PRIVATE-TOKEN": "token"},
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        service="gitlab",
    )
    item = await GitLabTracker(client, PROJECT).fetch_item(f"{PROJECT}#12")

    assert item.assignees == ["marie", "x"] and item.assignee_ids == ["42"]
    assert item.assignee_forge == ForgeInstance(
        provider="gitlab", base_url="https://tools.northwind.example/gitlab"
    )


def test_a_gitlab_issue_event_carries_the_ids_under_the_relative_url_root() -> None:
    project = {"path_with_namespace": PROJECT, "web_url": f"https://tools.northwind.example/gitlab/{PROJECT}"}
    base: dict[str, Any] = {
        "object_kind": "issue",
        "project": project,
        "object_attributes": {"iid": 7, "action": "update", "assignee_ids": [9]},
    }
    [plain] = parse_gitlab_event("Issue Hook", "g-1", base)
    assert plain.payload["assignee_ids"] == ["9"], "without the people, the attributes' ids"
    assert plain.payload["assignees_changed"] is False
    assert plain.payload["assignee_forge"] == {
        "provider": "gitlab",
        "base_url": "https://tools.northwind.example/gitlab",
    }
    changed = {
        **base,
        "assignees": [{"id": 42, "username": "marie"}],
        "changes": {"assignees": {"previous": [], "current": [{"id": 42}]}},
    }
    [event] = parse_gitlab_event("Issue Hook", "g-2", changed)
    assert event.payload["assignee_ids"] == ["42"] and event.payload["assignees_changed"] is True


def _plugin(fake: FakePluginTrackerServer) -> PluginTracker:
    client = PluginServerClient("http://forge.plugins.svc:8080/mcp", token="t0k", transport=fake.transport())
    return PluginTracker(client, "forgejo", "forgejo")


async def test_a_forgejo_plugin_s_item_names_its_assignees_ids_and_its_forge() -> None:
    fake = FakePluginTrackerServer()
    fake.add("forge/app#4", "Login loops")
    answer = fake._call("tracker_fetch_item", {"key": "forge/app#4"})["structuredContent"]
    answer |= {
        "assignees": ["marie"],
        "assignee_ids": [5, "6", True, "marie"],
        "assignee_forge": {"provider": "forgejo", "base_url": "https://Forge.Northwind.example/"},
    }
    fake.answers["tracker_fetch_item"] = {"structuredContent": answer}

    item = await _plugin(fake).fetch_item("forge/app#4")

    assert item.assignee_ids == ["5", "6"], "a boolean or a login is no id"
    assert item.assignee_forge == ForgeInstance(
        provider="forgejo", base_url="https://forge.northwind.example"
    )


@pytest.mark.parametrize(
    "forge",
    [
        None,
        {"provider": "bitbucket", "base_url": "https://b.example"},
        {"provider": "forgejo", "base_url": "x"},
    ],
)
async def test_a_plugin_s_ids_without_a_forge_it_may_name_offer_nothing(forge: Any) -> None:
    fake = FakePluginTrackerServer()
    fake.add("INC1", "VPN drops")
    answer = fake._call("tracker_fetch_item", {"key": "INC1"})["structuredContent"]
    answer |= {"assignee_ids": ["5"], "assignee_forge": forge}
    fake.answers["tracker_fetch_item"] = {"structuredContent": answer}

    item = await _plugin(fake).fetch_item("INC1")

    assert (item.assignee_ids, item.assignee_forge) == ([], None)


async def test_a_plugin_that_names_no_assignee_ids_is_unchanged() -> None:
    fake = FakePluginTrackerServer()
    fake.add("INC1", "VPN drops")
    item = await _plugin(fake).fetch_item("INC1")
    assert (item.assignee_ids, item.assignee_forge) == ([], None)


def test_the_helpers_read_ids_and_instances_strictly() -> None:
    assert ids_of([{"id": 1}, {"id": 1}, {"id": "02"}, {"id": None}, {"id": 1.5}, "x"]) == ["1", "02"]
    assert ids_of(None) == []
    assert github_instance(None) is None and github_instance("not a url") is None
    assert instance_of_page("gitlab", "https://gitlab.example/other/project", PROJECT) is None
    assert instance_of_page("gitlab", None, PROJECT) is None
    assert instance_of_page("jira", f"https://jira.example/{PROJECT}", PROJECT) is None

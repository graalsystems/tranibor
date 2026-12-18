"""A deployment's offline directory adds to the plugins the core ships; it does not replace them (#1464).

A deployment mounted its private plugins as `global.plugins.offline` (`TRANIBOR_PLUGINS_OFFLINE`): the image's
own plugins were then not read. The organisation's agent catalogue listed the private plugins' agents only,
publishing a workflow that named `spec-writer` installed none of the software-delivery agents, and the work
item's run was refused because the agent did not exist in the organisation. The catalogue is now the
deployment's directory over the built-in one: both are offered, and the deployment's wins on a plugin it also
has.
"""

from __future__ import annotations

import pathlib
import shutil
from collections.abc import Iterator

import pytest
from httpx import AsyncClient
from tranibor_core.agent_catalogue import builtin_directory

#: The archive the deployment's directory holds; a private plugin would sit beside it.
PRIVATE = "requests-1.1.4.tar.gz"


@pytest.fixture
def private_offline(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[pathlib.Path]:
    """The deployment's offline directory holds one plugin, not the software-delivery one."""
    from tranibor_api.config import reset_settings_cache

    builtin = builtin_directory()
    assert builtin is not None
    directory = tmp_path / "plugins-offline"
    directory.mkdir()
    shutil.copy(builtin / PRIVATE, directory / PRIVATE)
    monkeypatch.setenv("TRANIBOR_PLUGINS_OFFLINE", str(directory))
    reset_settings_cache()
    yield directory
    monkeypatch.undo()
    reset_settings_cache()


def test_the_catalogue_reads_both_directories(private_offline: pathlib.Path) -> None:
    from tranibor_api.services.agent_catalogue import offline_catalogue

    view = offline_catalogue()
    spec_writer = view.entry("spec-writer")
    assert spec_writer is not None and spec_writer.plugin == "software-delivery"
    brief_writer = view.entry("brief-writer")
    assert brief_writer is not None and brief_writer.plugin == "requests"


async def test_the_organisation_is_offered_the_built_in_agents(
    client: AsyncClient, admin: str, private_offline: pathlib.Path
) -> None:
    response = await client.get("/api/v1/orgs/northwind/agent-catalogue", params={"limit": 200})
    assert response.status_code == 200, response.text
    slugs = {item["slug"] for item in response.json()["items"]}
    assert {"spec-writer", "planner", "developer", "brief-writer"} <= slugs

# SPDX-License-Identifier: Apache-2.0
"""A plugin's server that did not answer says what it waits for (S100-21, #3977).

Asked for its tools while its settings are missing or while its pod starts, it read "All connection attempts
failed" and its connector was in error. It now keeps the state it is in (`unconfigured`, `deployed`) with
words that name the step left to do; a failure that is one keeps the words it came with."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from tranibor_adapters.fakes.kubernetes import FakeKubernetesApi

from .test_plugin_servers import ORG, _connector, _install, _mcp_server, _only, kube, secret_server

__all__ = ["kube", "secret_server"]
RAW = "All connection attempts failed"


def _nobody_answers(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError(RAW, request=request)


def _answers(status: int) -> httpx.MockTransport:
    return httpx.MockTransport(lambda _: httpx.Response(status, text="no"))


def _use(transport: httpx.AsyncBaseTransport) -> None:
    from tranibor_api.services.plugin_servers import use_plugin_transport

    use_plugin_transport(transport)


async def _by_the_schedule() -> None:
    from tranibor_api.config import get_settings
    from tranibor_api.services.connector_discovery import discover_one

    await discover_one((await _connector()).id, get_settings())


async def _reconfigured(days_ago: int) -> None:
    """Its settings changed: deployed again, last discovered `days_ago`."""
    from datetime import timedelta

    from tranibor_api.db.models import OrgConnector
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope(orgs="*") as session:
        row = await session.get(OrgConnector, (await _connector()).id)
        assert row is not None
        row.status, row.discovered_at = "deployed", utcnow() - timedelta(days=days_ago)


def _rollout(cluster: FakeKubernetesApi, reason: str, ready: int = 0) -> None:
    _only(cluster, "deployments")["status"] = {
        "readyReplicas": ready,
        "conditions": [{"type": "Progressing", "reason": reason}],
    }


@pytest.mark.parametrize("asked_by", ["a person", "the schedule"])
async def test_a_server_without_its_settings_says_which_are_missing(
    client: AsyncClient, admin: str, secret_server: FakeKubernetesApi, asked_by: str
) -> None:
    await _install(client)
    _use(httpx.MockTransport(_nobody_answers))
    if asked_by == "a person":
        refused = await client.post(f"{ORG}/connectors/hello/discover")
        assert refused.status_code == 409, refused.text
        assert "missing greeting; secrets not set: token" in refused.json()["detail"]
        assert RAW not in refused.text
    else:
        await _by_the_schedule()
    row = await _connector()
    assert (row.status, row.last_error) == (
        "unconfigured",
        "configuration incomplete: missing greeting; secrets not set: token",
    )
    assert row.discovered_at is not None, "asked again at its interval, not at every round"


@pytest.mark.parametrize("asked_by", ["a person", "the schedule"])
@pytest.mark.parametrize(
    "transport", [httpx.MockTransport(_nobody_answers), _answers(503)], ids=["tcp", "proxy"]
)
async def test_a_server_still_starting_says_so_and_stays_due(
    client: AsyncClient, admin: str, kube: FakeKubernetesApi, asked_by: str, transport: Any
) -> None:
    from tranibor_api.config import get_settings
    from tranibor_api.services.connector_discovery import candidates

    await _install(client)
    _use(_mcp_server(["say_hello"], []))
    await _by_the_schedule()
    connector_id = (await _connector()).id
    assert connector_id not in await candidates(get_settings()), "discovered a moment ago"
    await _reconfigured(1 if asked_by == "the schedule" else 0)
    _rollout(kube, "ReplicaSetUpdated")
    _use(transport)
    if asked_by == "a person":
        refused = await client.post(f"{ORG}/connectors/hello/discover")
        assert refused.status_code == 409 and "is starting" in refused.json()["detail"], refused.text
    else:
        await _by_the_schedule()
    row = await _connector()
    assert (row.status, row.last_error) == (
        "deployed",
        "the server is starting: it is not ready to answer yet",
    )
    assert connector_id in await candidates(get_settings()), "the schedule asks it again at its next round"

    _use(_mcp_server(["say_hello"], []))
    await _by_the_schedule()
    row = await _connector()
    assert (row.status, row.last_error) == ("ok", None)


@pytest.mark.parametrize(
    ("reason", "ready"),
    [("ProgressDeadlineExceeded", 0), ("NewReplicaSetAvailable", 0), ("NewReplicaSetAvailable", 1)],
    ids=["never came up", "came up and fell", "is up and cannot be reached"],
)
async def test_any_other_failure_is_one_and_keeps_its_words(
    client: AsyncClient, admin: str, kube: FakeKubernetesApi, reason: str, ready: int
) -> None:
    await _install(client)
    _rollout(kube, reason, ready)
    _use(httpx.MockTransport(_nobody_answers))
    failed = await client.post(f"{ORG}/connectors/hello/discover")
    assert failed.status_code == 502 and RAW in failed.text, failed.text
    row = await _connector()
    assert (row.status, row.last_error) == ("error", RAW)


async def test_a_server_that_answered_is_not_said_to_be_starting(
    client: AsyncClient, admin: str, kube: FakeKubernetesApi
) -> None:
    await _install(client)
    _rollout(kube, "ReplicaSetUpdated")
    _use(_answers(401))
    failed = await client.post(f"{ORG}/connectors/hello/discover")
    assert failed.status_code == 502, failed.text
    row = await _connector()
    assert row.status == "error" and "401" in str(row.last_error)


async def test_a_cluster_that_does_not_say_leaves_the_failure_as_it_is(
    client: AsyncClient, admin: str, kube: FakeKubernetesApi
) -> None:
    await _install(client)
    _use(httpx.MockTransport(_nobody_answers))
    kube.refuse[("GET", _only(kube, "deployments")["metadata"]["name"])] = 403
    failed = await client.post(f"{ORG}/connectors/hello/discover")
    assert failed.status_code == 502, failed.text
    assert (await _connector()).last_error == RAW

"""S89-24 (ADR 0241 §9): a subscription run's egress names its provider's hosts, and only that run's.

A run on its person's own subscription is the vendor's CLI on that person's runner, and the CLI reaches its
provider itself, through the CONNECT tunnel (ADR 0241 §5): without its provider's host in the run's network,
the egress proxy refuses that tunnel. The host is implied for a run whose credential is `subscription` and
whose backend is that provider's own CLI, and for no other run: a gateway run of the same project, a run
placed before placement was recorded, and a subscription credential on a backend that is no vendor's CLI
get none. Every deny list wins over it (the instance's, the organisation's ceiling, the project's), as it
wins over the repository's host; placement then refuses the subscription
(`apps/orchestrator/tests/test_placement.py`).

What is read here is `GET /internal/runs/{id}/network`, with the run's own token: what the egress proxy
asks before it opens a tunnel."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient

from .test_network_policy_api import _ceiling, _policy, _run

#: The spike's reading of the pinned packages (S89-07): the hosts the CLI reaches, as far as its source says.
FIXTURE = (
    Path(__file__).resolve().parents[3]
    / "packages"
    / "runner"
    / "tests"
    / "fixtures"
    / "subscription"
    / "from_source.json"
)
PROVIDER_HOST = "api.anthropic.com"
#: A run on Ada's subscription, at her runner: what placement records (S89-18).
SUBSCRIPTION = {"backend": "claude-code", "credential": "subscription", "executed_at": "outpost:ada-runner"}
#: The same agent on the organisation's gateway, on the platform.
GATEWAY = {"backend": "claude-code", "credential": "gateway", "executed_at": "platform"}


@pytest.fixture
def settings_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[pytest.MonkeyPatch]:
    """The environment, with the API's settings read again after the test changed it."""
    from tranibor_api.config import reset_settings_cache

    yield monkeypatch
    reset_settings_cache()


async def _network(client: AsyncClient, run_id: str, headers: dict[str, str]) -> dict[str, Any]:
    answered = await client.get(f"/api/v1/internal/runs/{run_id}/network", headers=headers)
    assert answered.status_code == 200, answered.text
    body: dict[str, Any] = answered.json()
    return body


def _proxy_lets_through(network: dict[str, Any], host: str) -> bool:
    """What the egress proxy decides of a tunnel to `host` from this answer (`egress/proxy.py`)."""
    from tranibor_core.network import allowed

    return allowed(host, [*network["allow"], *network["implied"]], network["deny"])[0]


async def test_a_subscription_run_reaches_its_provider_and_a_gateway_run_of_the_same_project_does_not(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    saved = await client.put(f"/api/v1/projects/{project['id']}/policy", json={"yaml": _policy(["pypi.org"])})
    assert saved.status_code == 200, saved.text
    subscription = await _run(project, "run-sub-1", **SUBSCRIPTION)
    gateway = await _run(project, "run-gw-1", **GATEWAY)
    unplaced = await _run(project, "run-old-1", backend="claude-code")

    mine = await _network(client, "run-sub-1", subscription)
    assert mine["implied"] == ["github.com", PROVIDER_HOST], "the repository's host, then the provider's"
    assert mine["allow"] == ["pypi.org"], "the project's list is unchanged: the host is implied, not allowed"
    assert _proxy_lets_through(mine, PROVIDER_HOST)

    for run_id, headers in (("run-gw-1", gateway), ("run-old-1", unplaced)):
        theirs = await _network(client, run_id, headers)
        assert theirs["implied"] == ["github.com"], f"{run_id} is no subscription run: no provider host"
        assert not _proxy_lets_through(theirs, PROVIDER_HOST), run_id

    # A run's token reads its own network only: the gateway run cannot read the subscription run's.
    refused = await client.get("/api/v1/internal/runs/run-sub-1/network", headers=gateway)
    assert refused.status_code == 403, refused.text


@pytest.mark.parametrize(
    ("backend", "why"),
    [
        ("codex", "no vendor's own CLI: no provider, no host"),
        ("gemini-cli", "the `google` provider has no host measured, and placement refuses it (ADR 0241 §12)"),
    ],
)
async def test_a_subscription_credential_on_another_backend_implies_no_host(
    client: AsyncClient, project: dict[str, Any], backend: str, why: str
) -> None:
    # The control, in the same project: the vendor's own CLI on the same subscription does get the host, so
    # what is absent below is absent because of the backend, not because no host is ever implied.
    control = await _run(project, f"run-sub-claude-beside-{backend}", **SUBSCRIPTION)
    claude = await _network(client, f"run-sub-claude-beside-{backend}", control)
    assert PROVIDER_HOST in claude["implied"] and _proxy_lets_through(claude, PROVIDER_HOST)

    headers = await _run(project, f"run-sub-{backend}", **{**SUBSCRIPTION, "backend": backend})
    network = await _network(client, f"run-sub-{backend}", headers)
    assert PROVIDER_HOST not in network["implied"], why
    assert not _proxy_lets_through(network, PROVIDER_HOST), why


@pytest.mark.parametrize("where", ["project", "ceiling", "instance"])
async def test_a_deny_list_wins_over_the_provider_s_host(
    client: AsyncClient,
    project: dict[str, Any],
    settings_env: pytest.MonkeyPatch,
    where: str,
) -> None:
    """Denied by the project's policy, the organisation's ceiling or the instance
    (`TRANIBOR_NETWORK_INSTANCE_DENY`): the host is not implied, the deny list names it, and the egress proxy
    refuses the tunnel, to a run placed before the deny list named it as to one placed after; each case
    first sees the host implied for the same project's subscription run, without the deny list. Placement
    then refuses a new subscription run (`test_placement.py::test_a_denied_provider_host_*`)."""
    from tranibor_api.config import reset_settings_cache

    saved = await client.put(f"/api/v1/projects/{project['id']}/policy", json={"yaml": _policy(["pypi.org"])})
    assert saved.status_code == 200, saved.text
    # The control: before any deny list names it, a subscription run of this project reaches its provider.
    before = await _run(project, f"run-sub-before-{where}", **SUBSCRIPTION)
    control = await _network(client, f"run-sub-before-{where}", before)
    assert control["implied"] == ["github.com", PROVIDER_HOST], where
    assert _proxy_lets_through(control, PROVIDER_HOST), where

    if where == "project":
        saved = await client.put(
            f"/api/v1/projects/{project['id']}/policy",
            json={"yaml": _policy(["pypi.org"], deny_domains=["anthropic.com"])},
        )
        assert saved.status_code == 200, saved.text
    elif where == "ceiling":
        assert (await _ceiling(client, {"deny_domains": ["*.anthropic.com"]})).status_code == 200
    else:
        settings_env.setenv("TRANIBOR_NETWORK_INSTANCE_DENY", "evil.example, api.anthropic.com")
        reset_settings_cache()
    headers = await _run(project, f"run-sub-denied-{where}", **SUBSCRIPTION)

    # The same run, asked again, and a new one: the deny list has taken the provider's host from both.
    for run_id, token in ((f"run-sub-before-{where}", before), (f"run-sub-denied-{where}", headers)):
        network = await _network(client, run_id, token)
        assert PROVIDER_HOST not in network["implied"], (where, run_id)
        assert network["implied"] == ["github.com"], "the deny list takes the provider's host only"
        assert not _proxy_lets_through(network, PROVIDER_HOST), (where, run_id)


def test_the_provider_s_hosts_are_the_spike_s_and_only_a_subscription_has_them() -> None:
    """The hosts come from one place (`tranibor_core.placement.PROVIDER_HOSTS`), which says what the spike
    read from the pinned packages' source: when S89-07's live half measures more, the fixture and the map
    move together, or this test turns red."""
    from tranibor_contracts.enums import RunCredential, SubscriptionProvider
    from tranibor_core.placement import PLACED_PROVIDERS, PROVIDER_HOSTS, provider_hosts

    known = json.loads(FIXTURE.read_text(encoding="utf-8"))["provider_hosts"]["known"]
    anthropic = SubscriptionProvider.ANTHROPIC
    assert list(PROVIDER_HOSTS[anthropic]) == known == [PROVIDER_HOST]
    assert all(PROVIDER_HOSTS.get(provider) for provider in PLACED_PROVIDERS), "a placed provider has hosts"
    assert provider_hosts(RunCredential.SUBSCRIPTION, anthropic) == (PROVIDER_HOST,)
    assert provider_hosts("subscription", anthropic) == (PROVIDER_HOST,)
    assert provider_hosts(RunCredential.GATEWAY, anthropic) == ()
    assert provider_hosts(None, anthropic) == ()
    assert provider_hosts(RunCredential.SUBSCRIPTION, None) == ()
    assert provider_hosts(RunCredential.SUBSCRIPTION, SubscriptionProvider.GOOGLE) == ()

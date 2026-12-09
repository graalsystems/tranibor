"""The network and the owners of a scope of several repositories (ADR 0275 §8, S58-10).

The run's implied hosts are the union of its members' hosts; an owner its organisation did not claim is
refused before any budget, non-retryable, as a configuration refusal. A scope of one keeps its one host.

Not proved here: `prepare_stage` calling them (S58-11 wires both); the API's `unclaimed_owners`, which
`apps/api/tests/test_scope_git_grants.py` proves.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from temporalio.exceptions import ApplicationError
from tranibor_contracts.policy import NetworkPolicy
from tranibor_orchestrator.activities.repositories import REPOSITORY_REFUSED, refuse_unclaimed_owners
from tranibor_orchestrator.activities.run_network import admit_network, run_network

PRIMARY = "https://github.com/acme/billing-api.git"
MEMBERS = [PRIMARY, "https://git.acme.example/finance/ledger.git", "https://github.com/acme/billing-web.git"]


def _bundle() -> Any:
    repo = SimpleNamespace(url=PRIMARY)
    network = NetworkPolicy(allow_domains=["pypi.org"])
    return SimpleNamespace(
        config=SimpleNamespace(delivery_section=SimpleNamespace(repo=repo)),
        ceiling=None,
        policy=SimpleNamespace(sandbox=SimpleNamespace(network=network)),
        slug="billing",
    )


def _settings() -> Any:
    return SimpleNamespace(network_instance_deny="")


def test_the_run_reaches_every_member_s_host_each_once() -> None:
    effective = run_network(_bundle(), None, _settings(), ["proxy.acme.example"], repo_urls=MEMBERS)
    assert effective.implied == ["github.com", "git.acme.example", "proxy.acme.example"]


def test_a_scope_of_one_keeps_its_one_host() -> None:
    target = "https://git.acme.example/finance/ledger.git"
    assert run_network(_bundle(), None, _settings(), repo_url=target).implied == ["git.acme.example"]
    assert run_network(_bundle(), None, _settings()).implied == ["github.com"], "the primary's"
    assert run_network(_bundle(), None, _settings(), with_repo=False, repo_urls=MEMBERS).implied == []


def test_an_agent_may_ask_for_any_member_s_host_at_admission() -> None:
    agent = SimpleNamespace(
        spec=SimpleNamespace(network=SimpleNamespace(domains=["git.acme.example"], builtin_web_tools=None)),
        agent=SimpleNamespace(slug="coder"),
    )
    with pytest.raises(ApplicationError):
        admit_network(_bundle(), agent, _settings(), repo_url=PRIMARY)
    admit_network(_bundle(), agent, _settings(), repo_urls=MEMBERS)  # a member's host is implied


def test_an_unclaimed_owner_is_refused_without_a_retry_naming_it() -> None:
    refuse_unclaimed_owners([])
    with pytest.raises(ApplicationError) as refused:
        refuse_unclaimed_owners(["acme-tools"])
    assert refused.value.type == REPOSITORY_REFUSED and refused.value.non_retryable
    assert "`acme-tools`" in str(refused.value)

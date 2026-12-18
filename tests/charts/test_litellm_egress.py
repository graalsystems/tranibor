"""The embedded LiteLLM reaches its upstream providers when the chart's network policies are on (#1203).

The release namespace denies egress by default and `tranibor-allow-platform` opens only what is in the
cluster: without `tranibor-litellm-egress` an embedded gateway answered for in-cluster models only. The policy
opens TCP 443 for the gateway's pods alone, to the Internet minus the private and link-local ranges (the
cluster's pods and Services among them), or to the operator's `global.gateway.egressCidrs`.
"""

from __future__ import annotations

import json
import pathlib
import shutil
import subprocess
from typing import Any

import pytest
import yaml

from .conftest import both_names, names_selected

CHART = pathlib.Path(__file__).resolve().parents[2] / "charts" / "tranibor"
POLICY = "tranibor-litellm-egress"
PRIVATE = {"10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16"}

pytestmark = pytest.mark.skipif(shutil.which("helm") is None, reason="helm absent")


def _policy(*json_sets: str) -> dict[str, Any] | None:
    command = ["helm", "template", "tranibor", str(CHART)]
    for value in json_sets:
        command += ["--set-json", value]
    rendered = subprocess.run(command, capture_output=True, text=True, check=False)
    assert rendered.returncode == 0, rendered.stderr[-800:]
    documents = [doc for doc in yaml.safe_load_all(rendered.stdout) if doc]
    return next(
        (d for d in documents if d["kind"] == "NetworkPolicy" and d["metadata"]["name"] == POLICY), None
    )


def test_the_embedded_gateway_reaches_https_outside_the_cluster_only() -> None:
    policy = _policy("global.gateway.embedded=true")
    assert policy is not None, "an embedded LiteLLM has no way to its providers"
    assert names_selected(policy["spec"]["podSelector"]) == both_names("litellm")
    assert policy["spec"]["policyTypes"] == ["Egress"]
    (rule,) = policy["spec"]["egress"]
    assert rule["ports"] == [{"protocol": "TCP", "port": 443}]
    (peer,) = rule["to"]
    assert peer["ipBlock"]["cidr"] == "0.0.0.0/0"
    assert set(peer["ipBlock"]["except"]) == PRIVATE


def test_the_operator_narrows_it_to_given_ranges() -> None:
    cidrs = ["203.0.113.0/24", "198.51.100.7/32"]
    policy = _policy("global.gateway.embedded=true", f"global.gateway.egressCidrs={json.dumps(cidrs)}")
    assert policy is not None
    (rule,) = policy["spec"]["egress"]
    assert [peer["ipBlock"] for peer in rule["to"]] == [{"cidr": cidr} for cidr in cidrs]


@pytest.mark.parametrize(
    "json_sets",
    [(), ("global.gateway.embedded=true", "networkPolicies.enabled=false")],
    ids=["external-gateway", "policies-off"],
)
def test_no_policy_without_an_embedded_gateway_under_network_policies(json_sets: tuple[str, ...]) -> None:
    assert _policy(*json_sets) is None

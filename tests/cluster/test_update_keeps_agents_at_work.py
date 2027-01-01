"""An update of the platform does not cut the agents at work (ADR TRANIBOR-24, nightly only).

WRITTEN, NOT EXECUTED by the agents that wrote it: it needs a cluster that runs LiteLLM with its database,
a Python image the namespace can pull, and a public host the cluster reaches. It was checked to collect
and to pass the linters, nothing more. It is designed to fail on a chart without `shutdown` blocks: the
gateway's stream is cut at the kubelet's 30 s and the provider logs a second request.

A step holds a slow download open through the egress proxy and another holds a model answer open through
the embedded gateway (one chunk per second for a minute), while every Deployment of the release is
restarted (the release's own, not the test's `drain-stub`, which plays the provider). Both must end
complete, with one attempt each: the provider saw one request, and the download, made by a client that does
not retry, arrived whole.

    TRANIBOR_CLUSTER_CONTEXT=kind-tranibor uv run pytest -m cluster \
        tests/cluster/test_update_keeps_agents_at_work.py

`TRANIBOR_CLUSTER_PUBLIC_FILE` names the large file on a public host (default below).
"""

from __future__ import annotations

import json
import os
import pathlib
import secrets
import subprocess
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

import pytest
import yaml

from .conftest import apply, kubectl, run_probe

pytestmark = pytest.mark.cluster

CHART = pathlib.Path(__file__).resolve().parents[2] / "charts" / "tranibor"
STUB = pathlib.Path(__file__).parent / "assets" / "drain_stub.py"
RELEASE = "drain"
PUBLIC_FILE = os.environ.get("TRANIBOR_CLUSTER_PUBLIC_FILE", "https://proof.ovh.net/files/100Mb.dat")
PUBLIC_HOST = urlsplit(PUBLIC_FILE).hostname or ""
RUN_ID = "drain-run"
# A made-up pair: the stub accepts any token.
RUN_TOKEN = "drain-token-not-a-credential"  # gitleaks:allow
STUB_URL = "http://drain-stub:8080"
GATEWAY_URL = f"http://{RELEASE}-litellm:4000"


def _stub_manifests(namespace: str) -> list[str]:
    labels = {"app": "drain-stub"}
    config = {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {"name": "drain-stub", "namespace": namespace},
        "data": {"drain_stub.py": STUB.read_text()},
    }
    deployment = {
        "apiVersion": "apps/v1",
        "kind": "Deployment",
        "metadata": {"name": "drain-stub", "namespace": namespace},
        "spec": {
            "replicas": 1,
            "selector": {"matchLabels": labels},
            "template": {
                "metadata": {"labels": labels},
                "spec": {
                    "containers": [
                        {
                            "name": "stub",
                            "image": "python:3.12-slim",
                            "command": ["python", "/stub/drain_stub.py"],
                            "env": [
                                {"name": "ALLOW_HOST", "value": PUBLIC_HOST},
                                {"name": "CHUNKS", "value": "70"},
                            ],
                            "ports": [{"containerPort": 8080}],
                            "readinessProbe": {"tcpSocket": {"port": 8080}},
                            "volumeMounts": [{"name": "stub", "mountPath": "/stub"}],
                        }
                    ],
                    "volumes": [{"name": "stub", "configMap": {"name": "drain-stub"}}],
                },
            },
        },
    }
    service = {
        "apiVersion": "v1",
        "kind": "Service",
        "metadata": {"name": "drain-stub", "namespace": namespace},
        "spec": {"selector": labels, "ports": [{"port": 8080, "targetPort": 8080}]},
    }
    return [json.dumps(config), json.dumps(deployment), json.dumps(service)]


def _values(path: pathlib.Path) -> None:
    path.write_text(
        yaml.safe_dump(
            {
                "global": {"egress": {"enabled": True}, "gateway": {"embedded": True}},
                "demoFakes": {"enabled": True},
                "networkPolicies": {"enabled": False},
                "tranibor-orchestrator": {"runner": {"skipOperatorCheck": True}},
                "tranibor-litellm": {
                    "models": [
                        {
                            "alias": "platform/slow",
                            "model": "openai/slow",
                            "apiBase": f"{STUB_URL}/v1",
                            "apiKeyEnv": "SLOW_KEY",
                        }
                    ],
                    "extraSecretEnv": [{"name": "SLOW_KEY", "secretName": "slow-key", "key": "key"}],
                },
            }
        )
    )


@pytest.fixture(scope="module")
def namespace(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    name = f"drain-{secrets.token_hex(3)}"
    kubectl("create", "namespace", name)
    try:
        kubectl("-n", name, "create", "secret", "generic", "slow-key", "--from-literal=key=not-a-credential")
        apply(_stub_manifests(name))
        kubectl("-n", name, "rollout", "status", "deploy/drain-stub", "--timeout=180s", timeout_s=240)
        reachable = run_probe(
            name, "probe-public", f"curl -sI -m 15 -o /dev/null -w '%{{http_code}}' {PUBLIC_FILE} || echo KO"
        )
        if not reachable.startswith("200"):
            pytest.skip(f"the public host {PUBLIC_HOST} is not reachable from this cluster ({reachable})")
        values = tmp_path_factory.mktemp("values") / "values.yaml"
        _values(values)
        subprocess.run(
            [
                "helm",
                "--kube-context",
                os.environ["TRANIBOR_CLUSTER_CONTEXT"],
                "upgrade",
                "--install",
                RELEASE,
                str(CHART),
                "-n",
                name,
                "-f",
                str(values),
                "--wait",
                "--timeout",
                "10m",
            ],
            check=True,
            timeout=700,
        )
        # The proxy asks the stub, not the platform's API, what the run may reach and reports to it.
        kubectl(
            "-n", name, "set", "env", "deploy/tranibor-egress", f"TRANIBOR_EGRESS_API_URL={STUB_URL}/api/v1"
        )
        kubectl("-n", name, "rollout", "status", "deploy/tranibor-egress", "--timeout=180s", timeout_s=240)
        yield name
    finally:
        subprocess.run(
            [
                "helm",
                "--kube-context",
                os.environ.get("TRANIBOR_CLUSTER_CONTEXT", ""),
                "uninstall",
                RELEASE,
                "-n",
                name,
            ],
            check=False,
            timeout=300,
        )
        kubectl("delete", "namespace", name, "--wait=false", "--ignore-not-found", check=False)


def _stub(namespace: str, path: str) -> object:
    out = run_probe(namespace, f"probe-{secrets.token_hex(2)}", f"curl -s -m 10 {STUB_URL}{path}")
    return json.loads(out)


def test_a_stream_through_the_proxy_and_a_model_answer_survive_the_restart_of_every_deployment(
    namespace: str,
) -> None:
    master_key = kubectl(
        "-n", namespace, "exec", f"deploy/{RELEASE}-litellm", "--", "printenv", "LITELLM_MASTER_KEY"
    ).strip()
    size = run_probe(
        namespace, "probe-size", f"curl -sI -m 15 {PUBLIC_FILE} | grep -i '^content-length' | tr -dc 0-9"
    )
    assert size.isdigit() and int(size) > 0
    # The stub does not check the token: any run id and token the proxy forwards to it are accepted.
    proxy = f"http://{RUN_ID}:{RUN_TOKEN}@tranibor-egress:3128"
    download = (
        f"HTTPS_PROXY={proxy} curl -s --limit-rate 500k -m 900 -o /dev/null "
        f"-w '%{{http_code}} %{{size_download}}' {PUBLIC_FILE}"
    )
    answer = (
        f"curl -sN -m 900 {GATEWAY_URL}/v1/chat/completions -H 'authorization: Bearer {master_key}' "
        "-H 'content-type: application/json' "
        '-d \'{"model":"platform/slow","stream":true,"messages":[{"role":"user","content":"go"}]}\''
        " | tail -c 300"
    )

    with ThreadPoolExecutor(max_workers=2) as pool:
        held_download = pool.submit(run_probe, namespace, "hold-download", download, timeout_s=1000)
        held_answer = pool.submit(run_probe, namespace, "hold-answer", answer, timeout_s=1000)
        # Only the release's Deployments: `drain-stub` is the provider and its counters live in memory.
        selector = f"app.kubernetes.io/instance={RELEASE}"
        kubectl("-n", namespace, "rollout", "restart", "deploy", "-l", selector, timeout_s=60)
        for deployment in kubectl("-n", namespace, "get", "deploy", "-l", selector, "-o", "name").split():
            kubectl("-n", namespace, "rollout", "status", deployment, "--timeout=600s", timeout_s=660)
        download_result, answer_result = held_download.result(), held_answer.result()

    assert download_result == f"200 {size}", "the download through the proxy ended complete"
    assert "LAST-CHUNK" in answer_result and "[DONE]" in answer_result, "the model answer ended complete"
    assert _stub(namespace, "/stub/requests") == {"model_requests": 1}, "the provider saw one attempt"
    # The proxy's journal is not asserted on for "one connection": its counters restart with each pod, so a
    # second attempt on the new pod would read as one too. `curl` does not retry, so a full download is one
    # attempt that was not cut.

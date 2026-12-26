# SPDX-License-Identifier: Apache-2.0
"""A work item's key may be longer than Kubernetes lets a label's value be: a rehearsal's is 67 characters.
Written as it is, the API server refuses the whole object (422) and the run never starts."""

from __future__ import annotations

import re
from typing import Any

import pytest
from tranibor_adapters.errors import ConfigurationError
from tranibor_adapters.executor.agent_sandbox import AgentSandboxExecutor
from tranibor_adapters.executor.k8s_job import KubernetesJobExecutor
from tranibor_adapters.executor.label_value import label_value
from tranibor_adapters.executor.tekton import TektonExecutor

from .test_k8s_job import _RecordingClient, _spec

#: The rule of the API server (`validation.IsValidLabelValue`).
VALID = re.compile(r"(([A-Za-z0-9][-A-Za-z0-9_.]*)?[A-Za-z0-9])?")
REHEARSAL = "TASK-make-01a10aff-again-01a2b488-rehearsal-20261226T2247Z-03460525"


@pytest.mark.parametrize(
    ("kind", "executor"), [("jobs", KubernetesJobExecutor), ("pipelineruns", TektonExecutor)]
)
async def test_a_long_key_does_not_refuse_the_run(kind: str, executor: Any) -> None:
    client = _RecordingClient()
    spec = _spec().model_copy(update={"labels": {"tranibor/work-item": REHEARSAL}})
    await executor(client=client).start(spec)
    made = next(body for method, path, body in client.calls if method == "POST" and path.endswith(kind))
    labels = made["metadata"]["labels"]
    assert labels["tranibor/work-item"] == REHEARSAL[:63]
    assert all(len(value) <= 63 and VALID.fullmatch(value) for value in labels.values()), labels


@pytest.mark.parametrize("executor", [KubernetesJobExecutor, TektonExecutor, AgentSandboxExecutor])
async def test_a_run_id_longer_than_a_label_is_refused_before_anything_is_created(executor: Any) -> None:
    """Never cut: its pods are selected by the whole id, and its end is the attempt."""
    client = _RecordingClient()
    long = "01a2b489-4090-753f-8858-9f3be49a367a-t-" + "a-transition-with-a-long-name" + "-1"
    spec = _spec().model_copy(update={"run_id": long, "labels": {"tranibor/run-id": long}})
    with pytest.raises(ConfigurationError, match=f"name at least {len(long) - 63} characters shorter"):
        await executor(client=client).start(spec)
    assert client.calls == []


@pytest.mark.parametrize(
    ("kind", "executor"), [("jobs", KubernetesJobExecutor), ("pipelineruns", TektonExecutor)]
)
async def test_the_run_s_own_labels_are_written_whole(kind: str, executor: Any) -> None:
    client = _RecordingClient()
    whole = "r" * 61 + "-1"
    cut = {"tranibor/run-id": "another", "tranibor/project": "another"}
    await executor(client=client).start(_spec().model_copy(update={"run_id": whole, "labels": cut}))
    made = next(body for method, path, body in client.calls if method == "POST" and path.endswith(kind))
    labels = made["metadata"]["labels"]
    assert (labels["tranibor/run-id"], labels["tranibor/project"]) == (whole, "demo")


@pytest.mark.parametrize(
    ("value", "written"),
    [
        ("BILLING-API-1", "BILLING-API-1"),
        ("a" * 63, "a" * 63),
        ("a" * 62 + "-b", "a" * 62),  # cut on a separator: a value ends with a letter or a digit
        ("group/project#12", "group-project-12"),
        ("été", "t"),
        ("", ""),
    ],
)
def test_a_label_value_is_one_the_api_server_takes(value: str, written: str) -> None:
    assert label_value(value) == written
    assert len(written) <= 63 and VALID.fullmatch(written)

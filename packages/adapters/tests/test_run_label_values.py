# SPDX-License-Identifier: Apache-2.0
"""A work item's key may be longer than Kubernetes lets a label's value be: a rehearsal's is 67 characters.
Written as it is, the API server refuses the whole object (422) and the run never starts."""

from __future__ import annotations

import re
from typing import Any

import pytest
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

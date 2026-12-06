"""The node-loss cluster test starts its clock once the worker's rollout is over.

`tests/cluster/test_node_loss.py::test_a_short_tolerance_divides_the_wait` cuts the worker's node and waits
for a pod it did not know before the cut. It waited for "only one *running* pod, on the node": a rollout
still in flight has a pending pod beside the running one it replaces, so the wait returned in the middle of
it, and the pod it then placed was among the known ones. The nightly's "What only holds on a real cluster"
job read "no replacement within 241s" twice (runs 46717969246 and 47508463076). CI has no cluster, so these
checks load the module by path with a scripted `kubectl`, as `test_canary_rollout_status.py` does.
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import pathlib
import sys
from collections.abc import Iterator
from types import ModuleType

import pytest

CLUSTER = pathlib.Path(__file__).resolve().parents[2] / "tests" / "cluster"
PACKAGE = "node_loss_cluster_tests"
NODE = "node-about-to-be-lost"


@pytest.fixture
def node_loss() -> Iterator[ModuleType]:
    """`tests/cluster/test_node_loss.py`, imported under a package of its own (it imports `.conftest`)."""
    spec = importlib.util.spec_from_file_location(
        PACKAGE, CLUSTER / "__init__.py", submodule_search_locations=[str(CLUSTER)]
    )
    assert spec is not None and spec.loader is not None
    package = importlib.util.module_from_spec(spec)
    sys.modules[PACKAGE] = package
    try:
        spec.loader.exec_module(package)
        yield importlib.import_module(f"{PACKAGE}.test_node_loss")
    finally:
        for name in [name for name in sys.modules if name == PACKAGE or name.startswith(f"{PACKAGE}.")]:
            del sys.modules[name]


def pod(name: str, phase: str, node: str = NODE, *, deleting: bool = False) -> dict:
    metadata: dict = {"name": name, "uid": name}
    if deleting:
        metadata["deletionTimestamp"] = "2026-12-05T10:30:00Z"
    return {"metadata": metadata, "spec": {"nodeName": node}, "status": {"phase": phase}}


def script(node_loss: ModuleType, monkeypatch: pytest.MonkeyPatch, *listings: list[dict]) -> list[int]:
    """`kubectl get pods` answers each listing in turn, then repeats the last one."""
    calls = [0]

    def kubectl(*args: str, **kwargs: object) -> str:
        calls[0] += 1
        return json.dumps({"items": listings[min(calls[0], len(listings)) - 1]})

    monkeypatch.setattr(node_loss, "kubectl", kubectl)
    monkeypatch.setattr(node_loss.time, "sleep", lambda _: None)
    return calls


def test_a_rollout_in_flight_is_waited_for(node_loss: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    rolling = [pod("worker-old", "Running"), pod("worker-new", "Pending")]
    done = [pod("worker-old", "Running", deleting=True), pod("worker-new", "Running")]
    calls = script(node_loss, monkeypatch, rolling, done)
    assert node_loss.single_pod_on("worker", NODE) == "worker-new"
    assert calls[0] == 2, "the wait returned while the rollout still had a pending pod"


def test_the_only_pod_must_run_on_the_node_about_to_be_lost(
    node_loss: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    script(node_loss, monkeypatch, [pod("worker-new", "Running", node="the-other-node")])
    with pytest.raises(AssertionError, match="not exactly one running `worker` pod on node-about-to-be-lost"):
        node_loss.single_pod_on("worker", NODE, timeout_s=0.01)

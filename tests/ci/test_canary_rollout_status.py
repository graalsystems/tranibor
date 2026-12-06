"""The canary cluster test waits for the Rollout's status instead of tripping on its absence (#2750).

`tests/cluster/test_canary.py` applies a Rollout and polls its `status`. Until the Argo Rollouts
controller reconciles the object there is no `status` at all, and the nightly's "What only holds on
a real cluster" job failed on a `KeyError: 'status'` whenever the first poll came too early. CI has
no cluster, so these checks load the module by path (as `test_live_require.py` loads the live
conftest), replace its `kubectl` with a scripted one, and prove the polling on the objects alone.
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
PACKAGE = "canary_cluster_tests"

UNRECONCILED = {"apiVersion": "argoproj.io/v1alpha1", "kind": "Rollout", "metadata": {"name": "x"}}
HEALTHY = {**UNRECONCILED, "status": {"phase": "Healthy", "readyReplicas": 4}}


@pytest.fixture
def canary() -> Iterator[ModuleType]:
    """`tests/cluster/test_canary.py`, imported under a package of its own (it imports `.conftest`)."""
    spec = importlib.util.spec_from_file_location(
        PACKAGE, CLUSTER / "__init__.py", submodule_search_locations=[str(CLUSTER)]
    )
    assert spec is not None and spec.loader is not None
    package = importlib.util.module_from_spec(spec)
    sys.modules[PACKAGE] = package
    try:
        spec.loader.exec_module(package)
        yield importlib.import_module(f"{PACKAGE}.test_canary")
    finally:
        for name in [name for name in sys.modules if name == PACKAGE or name.startswith(f"{PACKAGE}.")]:
            del sys.modules[name]


def script(canary: ModuleType, monkeypatch: pytest.MonkeyPatch, *objects: dict) -> list[int]:
    """`kubectl get rollout` answers each object in turn, then repeats the last one."""
    calls = [0]

    def kubectl(*args: str, **kwargs: object) -> str:
        calls[0] += 1
        return json.dumps(objects[min(calls[0], len(objects)) - 1])

    monkeypatch.setattr(canary, "kubectl", kubectl)
    monkeypatch.setattr(canary.time, "sleep", lambda _: None)
    return calls


def test_a_rollout_without_status_reads_as_an_empty_state(
    canary: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    script(canary, monkeypatch, UNRECONCILED)
    assert canary.status() == {}


def test_the_wait_goes_through_the_moment_before_the_controller_reconciles(
    canary: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = script(canary, monkeypatch, UNRECONCILED, UNRECONCILED, HEALTHY)
    state = canary.wait_for(lambda s: s.get("phase") == "Healthy", "phase Healthy", timeout=60)
    assert state == HEALTHY["status"]
    assert calls[0] == 3


def test_a_controller_that_never_reconciles_fails_with_a_named_timeout(
    canary: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    script(canary, monkeypatch, UNRECONCILED)
    with pytest.raises(AssertionError) as failure:
        canary.wait_for(lambda s: s.get("phase") == "Healthy", "phase Healthy", timeout=0)
    message = str(failure.value)
    assert "never reached phase Healthy within 0s" in message
    assert "never got a status" in message

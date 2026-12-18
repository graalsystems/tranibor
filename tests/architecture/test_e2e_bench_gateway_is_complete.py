"""The end-to-end bench's Temporal gateway answers every gesture of the API's gateway (#2503).

`tests/e2e/conftest.py`'s `BridgedTemporal` stands in for `tranibor_api.temporal.TemporalGateway`. A
gesture it lacked (`start_knowledge_sync`) failed in the API's `after_commit` with an AttributeError
on every project created from a template with knowledge, logged as a warning: nothing failed, and a
scenario that needed the sync could not be played. The e2e suite runs only under `-m e2e`, so this
guard lives in the default suite: a method added to the protocol and not to the bench is refused here.
"""

from __future__ import annotations

import importlib.util
import inspect
import sys
from pathlib import Path
from typing import Any

from tranibor_api.temporal import TemporalGateway

ROOT = Path(__file__).resolve().parents[2]
BENCH = ROOT / "tests" / "e2e" / "conftest.py"


def _bridged_temporal() -> Any:
    spec = importlib.util.spec_from_file_location("e2e_bench_conftest", BENCH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # Its dataclasses look their module up in `sys.modules` while they are built.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module.BridgedTemporal


def _gestures(cls: type) -> dict[str, Any]:
    return {
        name: member
        for name, member in vars(cls).items()
        if not name.startswith("_") and inspect.isfunction(member)
    }


def test_the_bench_answers_every_gesture_of_the_gateway() -> None:
    bench = _bridged_temporal()
    missing = sorted(set(_gestures(TemporalGateway)) - set(dir(bench)))
    assert not missing, f"BridgedTemporal lacks {missing}: add them to tests/e2e/conftest.py"


def test_each_gesture_is_a_coroutine_with_the_gateways_parameters() -> None:
    bench = _bridged_temporal()
    for name, member in _gestures(TemporalGateway).items():
        ours = getattr(bench, name)
        assert inspect.iscoroutinefunction(ours), name
        assert list(inspect.signature(ours).parameters) == list(inspect.signature(member).parameters), name

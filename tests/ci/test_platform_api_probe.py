"""The platform cluster test reads the API's answer once, and tries again when there is none.

`tests/cluster/test_platform_on_cluster.py` calls the API from a pod that runs `curl`. It read the answer
with `kubectl run --rm -i`, whose attach races a `curl` that ends at once: the nightly's "What only holds on a
real cluster" job read `{"status":"ok"}{"status":"ok"}` (the logs kubectl falls back on, then the attached
stream; run 47508463076) and, another night, nothing but `"curl-…" deleted` (run 45801818611). Both read as a
health of `None`, and the empty one was not even tried again. CI has no cluster, so these checks load the
module by path with a scripted `kubectl` that answers as the real one did, as `test_canary_rollout_status.py`
does.
"""

from __future__ import annotations

import importlib
import importlib.util
import pathlib
import sys
from collections.abc import Iterator
from types import ModuleType

import pytest

CLUSTER = pathlib.Path(__file__).resolve().parents[2] / "tests" / "cluster"
PACKAGE = "platform_cluster_tests"
OK = '{"status":"ok"}'


@pytest.fixture
def platform() -> Iterator[ModuleType]:
    """`tests/cluster/test_platform_on_cluster.py`, under a package of its own (it imports `.conftest`)."""
    spec = importlib.util.spec_from_file_location(
        PACKAGE, CLUSTER / "__init__.py", submodule_search_locations=[str(CLUSTER)]
    )
    assert spec is not None and spec.loader is not None
    package = importlib.util.module_from_spec(spec)
    sys.modules[PACKAGE] = package
    try:
        spec.loader.exec_module(package)
        yield importlib.import_module(f"{PACKAGE}.test_platform_on_cluster")
    finally:
        for name in [name for name in sys.modules if name == PACKAGE or name.startswith(f"{PACKAGE}.")]:
            del sys.modules[name]


def script(
    platform: ModuleType, monkeypatch: pytest.MonkeyPatch, *, attached: list[str], logs: list[tuple[str, str]]
) -> None:
    """A `kubectl` that answers each probe in turn: `attached` is what `run --rm -i` printed, `logs` the
    phase and the logs of a pod read once it ended."""
    probe = [0]

    def kubectl(*args: str, **kwargs: object) -> str:
        if args[2:3] == ("run",) or args[:1] == ("apply",):
            probe[0] += 1
        if args[2:3] == ("run",):
            return attached[min(probe[0], len(attached)) - 1]
        phase, text = logs[min(probe[0], len(logs)) - 1]
        if "jsonpath={.status.phase}" in args:
            return phase
        if "logs" in args:
            return text
        return ""

    conftest = sys.modules[f"{PACKAGE}.conftest"]
    for module in (platform, conftest):
        monkeypatch.setattr(module, "kubectl", kubectl)
    monkeypatch.setattr(platform.time, "sleep", lambda _: None)


def test_an_answer_printed_twice_by_the_attach_reads_as_one(
    platform: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    attached = f'{OK}{OK}"curl-91831" deleted from choregos-platform-test namespace'
    script(platform, monkeypatch, attached=[attached], logs=[("Succeeded", OK)])
    assert platform.api("GET", "/healthz") == {"status": "ok"}


def test_a_probe_with_no_answer_is_tried_again(platform: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    script(
        platform,
        monkeypatch,
        attached=['"curl-86318" deleted from choregos-platform-test namespace', OK],
        logs=[("Failed", "curl: (7) Failed to connect to api port 8000"), ("Succeeded", OK)],
    )
    assert platform.api("GET", "/healthz") == {"status": "ok"}


def test_no_answer_at_all_fails_naming_what_curl_said(
    platform: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    script(platform, monkeypatch, attached=[""], logs=[("Failed", "curl: (7) Failed to connect")])
    said = "no JSON answer from the API: 'curl: \\(7\\) Failed to connect'"
    with pytest.raises(AssertionError, match=said):
        platform.api("GET", "/healthz", tries=2)


def test_the_answer_is_the_first_json_object_in_the_logs(platform: ModuleType) -> None:
    assert platform.answer_of(f"{OK}\n") == {"status": "ok"}
    assert platform.answer_of(f'{OK}{{"status":"later"}}') == {"status": "ok"}

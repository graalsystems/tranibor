"""A failed Tekton agent run says why (#3400).

`hosted-cluster` failed on every PR of 18-19 December with `uid None` and `{}`, and the cause (the runner's
`AttributeError` in `guard_rails`, the cluster run's in-memory API lacking `on_scope_granted`, fixed by #3403)
was in a log that nothing printed beside the assertion. A cluster cannot be run here: these checks hold what
a failure shows, and the cluster job itself keeps proving the run.
"""

from __future__ import annotations

import inspect

from . import test_tekton_agent_run as module

TRACEBACK = "AttributeError: 'InMemoryApi' object has no attribute 'on_scope_granted'"


def _failed_outcome() -> dict[str, object]:
    return {
        "condition": {"status": "False", "reason": "Failed", "message": "Tasks Completed: 1 (Failed: 1)"},
        "result": {},
        "results": {},
        "written": {"path": "notes/s87-06.md", "uid": None, "runner_uid": 1000},
        "events": [],
        "log": "noise\n" * 2000 + TRACEBACK,
    }


def test_the_report_carries_the_condition_and_the_end_of_the_step_log() -> None:
    report = module.agent_run_report(_failed_outcome())
    assert "Failed: Tasks Completed: 1 (Failed: 1)" in report
    assert TRACEBACK in report
    assert len(report) < 4000, "the end of the log, not all of it"


def test_a_run_with_no_log_still_reports() -> None:
    assert "PipelineRun" in module.agent_run_report({})


def test_every_assertion_of_the_run_prints_the_report() -> None:
    """Dropping the report from an assertion would bring back `uid None` with no cause."""
    for name in (
        "test_the_run_journals_that_its_agent_runs_in_a_container",
        "test_the_agent_ran_in_the_sidecar_and_wrote_in_the_tasks_workspace",
        "test_the_run_ends_done_and_the_pipeline_run_succeeds",
    ):
        assert "agent_run_report(outcome)" in inspect.getsource(getattr(module, name)), name


def test_the_fixture_hands_the_log_over() -> None:
    assert '"log": logs' in inspect.getsource(module.outcome.__wrapped__)  # type: ignore[attr-defined]


def test_the_in_memory_api_has_every_method_the_runner_calls_on_its_client() -> None:
    """The cause of #3400: `guard_rails` began to call `client.on_scope_granted` (#3267) and the cluster
    run's in-memory API did not have it, so every Tekton agent run ended in an `AttributeError`. The runner's
    own `client.<name>` calls are read from its source, the double's methods from its class: no cluster."""
    import ast
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[2]
    runner = ast.parse((root / "packages/runner/src/tranibor_runner/runner.py").read_text(encoding="utf-8"))
    called = {
        node.attr
        for node in ast.walk(runner)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "client"
    }
    assert "on_scope_granted" in called, "the scan no longer sees the call that broke the run"
    double = ast.parse((root / "tests/cluster/assets/tekton_agent_run.py").read_text(encoding="utf-8"))
    (api,) = [n for n in double.body if isinstance(n, ast.ClassDef) and n.name == "InMemoryApi"]
    provided = {n.name for n in api.body if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)}
    # `aclose`: the HTTP client the runner closes when it made it. `fetch_git_grants`: only for a scope of
    # several repositories, which this run (one note, no repository) is not.
    missing = sorted(called - provided - {"aclose", "fetch_git_grants"})
    assert not missing, f"the cluster run's InMemoryApi lacks {missing}: the runner calls them on its client"

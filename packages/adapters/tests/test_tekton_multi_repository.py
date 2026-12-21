"""ADR 0275 §3 (S58-10): a scope of several repositories gets no `git-clone` task, the runner clones each
member into its own directory (S58-09); a scope of one gets the PipelineRun it got before, to the byte.

Not proved here: that the runner clones the members (S58-09), nor a PipelineRun on a real cluster.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from tranibor_adapters.executor.tekton import TektonExecutor
from tranibor_contracts import StageInput
from tranibor_core.domain import StageJobSpec

EXAMPLE = (
    Path(__file__).resolve().parents[2]
    / "contracts"
    / "schemas"
    / "examples"
    / "stage-input.multi-repository.example.json"
)

#: sha256 of the canonical JSON of the PipelineRun of a scope of one, measured before S58-10 changed the
#: executor. A change of this digest is a change of every single-repository run: say why in the PR.
#: 0.34.0 (ADR 0176, R4): the step's five `CHOREGOS_*` variables are no longer written beside their
#: `TRANIBOR_*` twins; the run rendered before differs from this one by those five entries alone.
#: 0.34.0 (ADR 0226, R9b): the agent step's pod is named `tranibor-runner` and no longer carries
#: `choregos/sandbox`; against the run rendered before, those two labels alone differ.
#: 0.34.0 (ADR 0226, R7): the run's `choregos/run-id` and `choregos/project` labels are no longer written
#: beside their `tranibor/*` twins; against the run rendered before, those two labels alone differ.
ONE_REPOSITORY_DIGEST = "d974de63adc2d5794b14086981514995b0780b80e5f6ed5bf18a359f4db1940b"


def _stage_input(*, several: bool) -> StageInput:
    example: dict[str, Any] = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    if not several:
        example["delivery"].pop("repositories")
    return StageInput.model_validate(example)


def _run(*, several: bool) -> dict[str, Any]:
    spec = StageJobSpec(
        run_id="r-1",
        project_slug="demo",
        namespace="proj-demo-runners",
        runner_image="registry.example/tranibor-runner:1.0",
        api_url="http://tranibor-api:8000",
        run_token="token",
        gateway_key="gk",
        env={"HTTP_PROXY": "http://egress:3128"},
        runtime_class="kata-vm-isolation",
        stage_input=_stage_input(several=several),
    )
    return TektonExecutor(client=object())._pipeline_run(spec, "run-r-1")  # type: ignore[arg-type]


def _digest(run: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(run, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def test_a_scope_of_one_gets_the_pipeline_run_it_got_before_to_the_byte() -> None:
    run = _run(several=False)
    clone, stage = run["spec"]["pipelineSpec"]["tasks"]
    assert clone["taskRef"] == {"name": "git-clone"} and stage["runAfter"] == ["clone"]
    params = {p["name"]: p["value"] for p in run["spec"]["params"]}
    assert params["repo-url"] == "https://github.com/acme/billing-api.git"
    assert _digest(run) == ONE_REPOSITORY_DIGEST, "a single-repository PipelineRun changed"


def test_a_scope_of_several_has_no_clone_task_the_runner_clones_each_member() -> None:
    run = _run(several=True)
    tasks = run["spec"]["pipelineSpec"]["tasks"]
    assert [t["name"] for t in tasks] == ["agent-stage"], "one git-clone task cannot clone three members"
    assert "runAfter" not in tasks[0]
    assert all(t.get("taskRef") != {"name": "git-clone"} for t in tasks)
    # The parameters keep their names (an older controller's view of the run is unchanged); with no clone
    # task, none reads `repo-url`, which names the lead member for whoever looks at the run.
    params = {p["name"]: p["value"] for p in run["spec"]["params"]}
    assert params["repo-url"] == "https://github.com/acme/billing-api.git"
    assert params["revision"] == "main"

"""The CI job that runs the personal installation to a finished work item (S89-32).

Without it, "a person can install it and get a request done" is a sentence in `docs/personal.md`. These
checks keep the job from losing what makes it a proof: building the images it runs, naming them by digest
in the CLI's own manifest, driving the CLI's `init` and `up` and the owner's request, being waited for by
the gate, cleaning up, and running again at night on the published release.
"""

from __future__ import annotations

import json
import pathlib
import re
from typing import Any

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
CI = ROOT / ".github" / "workflows" / "ci.yml"
NIGHTLY = ROOT / ".github" / "workflows" / "nightly.yml"


def _load(path: pathlib.Path) -> dict[str, Any]:
    return dict(yaml.safe_load(path.read_text(encoding="utf-8")))


def _job(path: pathlib.Path) -> dict[str, Any]:
    return dict(_load(path)["jobs"]["personal-install"])


def _runs(job: dict[str, Any]) -> list[str]:
    return [str(step.get("run", "")) for step in job["steps"]]


def test_the_job_builds_names_and_drives_the_installation_in_that_order() -> None:
    runs = _runs(_job(CI))
    order = [
        next(i for i, r in enumerate(runs) if needle in r)
        for needle in (
            "personal_install_check.py images",
            "personal_install_check.py manifest",
            "personal_install_check.py run",
        )
    ]
    assert order == sorted(order), "the manifest names images that were built, before anything starts them"
    assert (ROOT / "tools/personal_install_check.py").exists()
    (daemon,) = [r for r in runs if "/etc/docker/daemon.json" in r]
    settings = json.loads(re.search(r"echo '(\{.*\})'", daemon).group(1))  # type: ignore[union-attr]
    assert settings["features"]["containerd-snapshotter"] is True, "compose starts an image by its digest"
    assert daemon.index("daemon.json") < daemon.index("restart docker"), "the engine restarts to read it"
    (run,) = [r for r in runs if "personal_install_check.py run" in r]
    assert '--data-dir "$TRANIBOR_DATA_DIR"' in run and "--tranibor" in run


def test_the_api_image_serves_the_runner_the_installation_fetches() -> None:
    # `tranibor local up` fetches the runner from the stack's `/downloads/outpost/`: an API image built
    # without the binaries serves no runner manifest (404), and main's first run with the variable set
    # stopped at `up` (run 48294789853). The binary and its manifest are built before the images, and handed
    # to the API image.
    runs = _runs(_job(CI))
    built = next(i for i, r in enumerate(runs) if "build.py --manylinux --target outpost" in r)
    assert "release.py dist/outpost" in runs[built] and "--kind outpost" in runs[built]
    (images,) = [i for i, r in enumerate(runs) if "personal_install_check.py images" in r]
    assert built < images and "--outpost-dir dist/outpost" in runs[images]


def test_the_job_shows_the_logs_when_it_fails_and_always_tears_down() -> None:
    by_condition = {str(s.get("if")): str(s.get("run", "")) for s in _job(CI)["steps"]}
    assert "local logs" in by_condition["failure()"]
    assert "local down" in by_condition["always()"]


#: What the job needs before it can be green (the notes' S89-32 row): until each has landed the job is
#: not run, so that a known red is neither a requirement of the gate nor a nightly alert.
READY = "vars.PERSONAL_INSTALL_READY == 'true'"


def test_the_gate_waits_for_it() -> None:
    assert "personal-install" in _load(CI)["jobs"]["ci-ok"]["needs"]


def test_a_job_known_to_be_red_does_not_run_until_its_prerequisites_have_landed() -> None:
    """S89-31 (a `personal-assistant` entry in the core's lock) is the red the job shows (S89-26b, the API
    serving `/downloads/outpost/`, has landed); the repository variable is set when it is in. The gate accepts
    a skipped job, so the gate does not wait on a red it knows."""
    assert READY in str(_job(CI)["if"]).replace("\n", " ")
    assert READY in str(_job(NIGHTLY)["if"]).replace("\n", " ")
    assert "&&" in str(_job(CI)["if"]), (
        "the variable is a condition besides the path filter, not another way in"
    )
    assert not _job(CI).get("continue-on-error")


def test_it_runs_when_the_installation_changes_and_in_every_full_run() -> None:
    workflow = _load(CI)
    condition = _job(CI)["if"]
    assert "needs.changes.outputs.personal-install == 'true'" in condition
    assert "needs.changes.outputs.full == 'true'" in condition and "refs/heads/main" not in condition
    assert workflow["jobs"]["changes"]["outputs"]["personal-install"]
    (filter_step,) = [s for s in workflow["jobs"]["changes"]["steps"] if s.get("id") == "filter"]
    paths = yaml.safe_load(filter_step["with"]["filters"])["personal-install"]
    for path in (
        "deploy/personal/**",
        "packages/cli/**",
        "packages/runner/**",
        "tools/personal_install_check.py",
        "tools/cli_binary/**",
        "apps/api/src/tranibor_api/personal_installation.py",
        "apps/api/src/tranibor_api/outposts/**",
        "apps/api/src/tranibor_api/migrations/**",
    ):
        assert path in paths, path
    # About 29 min a run: the whole API and orchestrator sent it on almost every pull request.
    assert not {"apps/api/**", "apps/orchestrator/**"} & set(paths)


def test_it_runs_every_night_on_the_published_release_and_the_alert_reads_it() -> None:
    nightly = _load(NIGHTLY)
    job = _job(NIGHTLY)
    text = "\n".join(_runs(job))
    assert "gh release download" in text and "personal_install_check.py run" in text
    (download,) = [r for r in _runs(job) if "gh release download" in r]
    binary = re.search(r"--pattern (\S+)", download).group(1)  # type: ignore[union-attr]
    assert f'--tranibor "$RUNNER_TEMP/{binary}"' in text, "the night drives the binary it downloaded"
    assert '--data-dir "$TRANIBOR_DATA_DIR"' in text
    assert "images --version" not in text, "the night runs what was published, it builds no image of its own"
    # Only the scripted agent, over the release's runner image, before the run (#3011).
    runs = _runs(job)
    (scripted,) = [i for i, r in enumerate(runs) if "personal_install_check.py scripted-runner" in r]
    assert scripted < next(i for i, r in enumerate(runs) if "personal_install_check.py run" in r)
    assert '--version "${version#v}"' in runs[scripted] and "gh release view" in runs[scripted]
    assert any("cosign-installer" in str(s.get("uses", "")) for s in job["steps"]), (
        "the digests come from cosign"
    )
    assert "personal-install" in nightly["jobs"]["alerte"]["needs"]
    assert not job.get("continue-on-error")


STATUS = ROOT / "docs" / "plan" / "status" / "S89.md"


def _status_row(story: str) -> str:
    for line in STATUS.read_text(encoding="utf-8").splitlines():
        if line.startswith(f"| {story} |"):
            return line
    raise AssertionError(f"no status row for {story}")


def test_the_gate_variable_is_named_where_a_forgotten_switch_would_hide_the_job() -> None:
    # The job is skipped (and the gate stays green) until the repository variable is `true`. Nothing else
    # reminds anyone, so the rows of the stories that unblock it, and the job's own, must name it, and the
    # job's row must not claim done before it has run green.
    for story in ("S89-31", "S89-32"):
        assert "PERSONAL_INSTALL_READY" in _status_row(story), story
    # The two jobs that left that switch for their own (#3011) name theirs on their stories' rows.
    assert "SCENARIO_ONE_READY" in _status_row("S89-47")
    assert "DESKTOP_E2E_LINUX_READY" in _status_row("S89-49")
    row = _status_row("S89-32")
    assert "✅" not in row.split("|")[3], "S89-32 is not done until the job has run green"

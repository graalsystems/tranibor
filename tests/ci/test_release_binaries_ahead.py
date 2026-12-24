"""The release does not wait an hour for macOS binaries (ADR 0377).

They can be built before the tag by dispatching `release-binaries.yml`, the release builds what is missing,
and only the API image, which carries them, waits. These tests read the workflows;
`tests/tools/test_release_binaries.py` plays what is reused and what is refused. What only a real tag proves:
GitHub's own handling of the called workflow, of the aliased steps and of an artifact read across runs.
"""

from __future__ import annotations

import importlib.util
import pathlib
import sys
from typing import Any

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
JOB_IMAGES = {
    "job-image-manifest",
    "procurement-job-image-manifest",
    "render-check-job-image-manifest",
    "make-job-image-manifest",
}
_spec = importlib.util.spec_from_file_location("release_binaries", ROOT / "tools" / "release_binaries.py")
assert _spec is not None and _spec.loader is not None
TOOL = importlib.util.module_from_spec(_spec)
sys.modules["release_binaries"] = TOOL
_spec.loader.exec_module(TOOL)
BINARIES = {"prebuilt-binaries", "release-binaries", "cli-release", "outpost-release"}


def _workflow(name: str) -> dict[Any, Any]:
    return dict(yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8")))


def _release() -> dict[str, Any]:
    return dict(_workflow("release.yml")["jobs"])


def _before(jobs: dict[str, Any], job: str) -> set[str]:
    """Every job that has to succeed before this one starts."""
    direct = jobs[job].get("needs", [])
    direct = [direct] if isinstance(direct, str) else direct
    return set(direct).union(*(_before(jobs, name) for name in direct))


def test_the_binaries_can_be_built_by_hand_all_or_one_at_a_time() -> None:
    triggers = _workflow("release-binaries.yml")[True]  # PyYAML reads the bare key `on` as True.
    assert set(triggers) == {"workflow_dispatch", "workflow_call"}, "never a pull request, never a push"
    only = triggers["workflow_dispatch"]["inputs"]["only"]
    assert only["type"] == "choice" and only["default"] == "all"
    assert set(triggers["workflow_dispatch"]["inputs"]) == {"only"}, "an input that changed what is built"
    assert only["options"] == ["all", "cli", "outpost", *(target.name for target in TOOL.TARGETS)]


def test_a_file_built_ahead_is_kept_for_days_and_one_of_a_release_for_one() -> None:
    workflow = _workflow("release-binaries.yml")
    upload = workflow["jobs"]["build"]["steps"][-1]
    assert upload["with"]["retention-days"] == "${{ inputs.retention-days || 7 }}"
    assert workflow[True]["workflow_call"]["inputs"]["retention-days"]["default"] == 1


def test_a_linux_job_plans_and_the_build_makes_what_it_says_is_missing() -> None:
    jobs = _release()
    plan = jobs["prebuilt-binaries"]
    assert plan["runs-on"] == "ubuntu-latest"
    (step,) = [s for s in plan["steps"] if s.get("id") == "plan"]
    assert step["run"] == 'python3 tools/release_binaries.py plan --commit "$GITHUB_SHA" --out dist/prebuilt'
    build = jobs["release-binaries"]
    assert build["needs"] == "prebuilt-binaries" and "if" not in build
    assert build["with"]["only"] == "${{ needs.prebuilt-binaries.outputs.missing }}"


def test_a_job_that_reads_other_runs_does_nothing_else() -> None:
    jobs = _release()
    assert _workflow("release.yml")["permissions"] == {"contents": "read"}
    readers = {n: job["permissions"] for n, job in jobs.items() if "actions" in job.get("permissions", {})}
    assert "prebuilt-binaries" in readers
    assert all(rights == {"contents": "read", "actions": "read"} for rights in readers.values()), readers
    assert jobs["release-binaries"]["permissions"] == {"contents": "read"}


def test_what_was_built_ahead_joins_the_rest_before_it_is_summed_and_signed_here() -> None:
    jobs = _release()
    for kind, own in (("cli", "cli-tranibor-*"), ("outpost", "outpost-tranibor-outpost-*")):
        kept = [
            s["with"] for s in jobs["prebuilt-binaries"]["steps"] if "upload-artifact" in s.get("uses", "")
        ]
        assert [w["path"] for w in kept if w["name"] == f"prebuilt-{kind}"] == [f"dist/prebuilt/{kind}"]
        release = jobs[f"{kind}-release"]
        steps = release["steps"]
        downloads = [s["with"] for s in steps if "download-artifact" in s.get("uses", "")]
        assert [(w["pattern"], w["path"]) for w in downloads] == [
            (own, f"dist/{kind}"),
            (f"prebuilt-{kind}*", f"dist/{kind}"),
        ]
        signed = [s for s in steps if "cosign sign-blob" in s.get("run", "")]
        assert len(signed) == 1 and release["permissions"]["id-token"] == "write"
        assert steps.index(signed[0]) > max(steps.index(s) for s in steps if "download-artifact" in str(s))
    # A keyless certificate names the workflow file that asks for it: none is asked for in a called one.
    called = [job for job in jobs.values() if "uses" in job]
    assert called and not [job for job in called if "id-token" in job["permissions"]]


def test_only_the_api_image_waits_for_the_binaries() -> None:
    jobs = _release()
    assert _before(jobs, "api-image") >= BINARIES
    for name in ("images", "manifest", *JOB_IMAGES):
        assert not _before(jobs, name) & BINARIES, f"{name} waits for a macOS runner"
    carries = [s for s in jobs["images"]["steps"] if "matrix.image == 'api'" in str(s)]
    assert carries and "api" not in jobs["images"]["strategy"]["matrix"]["image"]


def test_nothing_is_announced_before_every_image_is_published_and_signed() -> None:
    jobs = _release()
    images = {"manifest", "api-manifest", *JOB_IMAGES}
    assert images == {name for name, job in jobs.items() if "cosign sign --yes" in str(job.get("steps"))}
    for name in ("chart", "pypi", "changelog", "desktop-publish", "local-install-pin"):
        assert _before(jobs, name) >= images, name


def test_a_tag_that_is_not_the_commit_s_version_stops_everything() -> None:
    """The images used to wait for the binaries' smoke test, which refused such a tag before any push."""
    jobs = _release()
    (check,) = [s["run"] for s in jobs["tag-version"]["steps"] if "run" in s]
    assert check == 'python3 tools/bump_version.py "${GITHUB_REF_NAME#v}" --check'
    first = {"tag-version", *_before(jobs, "tag-version")}
    assert [name for name in jobs if name not in first and "tag-version" not in _before(jobs, name)] == []


def test_no_expression_is_written_into_a_script() -> None:
    """A value reaches a script through its environment, never as text of the script."""
    for name, job in _workflow("release-binaries.yml")["jobs"].items():
        assert not [s for s in job["steps"] if "${{" in s.get("run", "")], name
    for name in ("tag-version", "prebuilt-binaries"):
        assert not [s for s in _release()[name]["steps"] if "${{" in s.get("run", "")], name

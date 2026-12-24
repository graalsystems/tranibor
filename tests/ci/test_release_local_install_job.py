"""The release proposes the local install's new default only once its images exist (#3713).

`release.yml`, job `local-install-pin`: it waits for every image to be pushed and signed, writes one branch
and one pull request with the workflow's own token, and nothing depends on it. The tool it runs is played in
`tests/tools/test_local_install_pin.py`. The job runs on a version tag only: nothing here proves it.
"""

from __future__ import annotations

import pathlib
from typing import Any

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
JOB = "local-install-pin"


def _release() -> dict[str, Any]:
    return dict(yaml.safe_load((ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")))


def _needed(jobs: dict[str, Any], job: str) -> set[str]:
    direct = jobs[job].get("needs", [])
    direct = [direct] if isinstance(direct, str) else direct
    return set(direct).union(*(_needed(jobs, name) for name in direct))


def test_it_comes_after_every_image_the_local_install_pulls_is_pushed_and_signed() -> None:
    needed = _needed(_release()["jobs"], JOB)
    assert {"images", "manifest", "api-manifest", "procurement-job-image-manifest"} <= needed


def test_it_proposes_to_main_and_never_pushes_it() -> None:
    steps = _release()["jobs"][JOB]["steps"]
    [checkout] = [step for step in steps if "uses" in step]
    assert checkout["with"] == {"ref": "main"}, "the default is moved on main, not on the tag"
    [run] = [step for step in steps if "run" in step]
    assert run["run"] == 'python3 tools/local_install_pin.py "${GITHUB_REF_NAME#v}" --pull-request'
    assert run["env"] == {"GH_TOKEN": "${{ github.token }}"}


def test_its_failure_leaves_the_release_as_published() -> None:
    jobs = _release()["jobs"]
    assert jobs[JOB]["continue-on-error"] is True
    assert not [name for name in jobs if JOB in _needed(jobs, name)], "nothing waits for it"


def test_it_alone_may_open_a_pull_request() -> None:
    workflow = _release()
    assert workflow["permissions"] == {"contents": "read"}
    jobs = workflow["jobs"]
    assert jobs[JOB]["permissions"] == {"contents": "write", "pull-requests": "write"}
    others = [name for name, job in jobs.items() if "pull-requests" in job.get("permissions", {})]
    assert others == [JOB]

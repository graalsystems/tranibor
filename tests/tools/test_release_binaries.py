"""`tools/release_binaries.py` (ADR 0377): what a release takes of the binaries built before its tag.

The API is a dictionary with the shapes GitHub answers. Every condition of the reuse has a case where it alone
is broken, and the binary is then built again. What these cannot prove: the token's rights on a real tag.
"""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import io
import json
import pathlib
import subprocess
import sys
import zipfile
from collections.abc import Callable
from typing import Any

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("release_binaries", ROOT / "tools" / "release_binaries.py")
assert _spec is not None and _spec.loader is not None
rb = importlib.util.module_from_spec(_spec)
sys.modules["release_binaries"] = rb
_spec.loader.exec_module(rb)

REPOSITORY = "acme/platform"
COMMIT = "a" * 40
MAC = "tranibor-macos-arm64"
ALL = [target.name for target in rb.TARGETS]
REPO = {"id": 7, "full_name": REPOSITORY}


def _zip(name: str, content: bytes = b"binary") -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(name, content)
    return buffer.getvalue()


class Api:
    """The runs, jobs and artifacts of a repository, answered page by page."""

    def __init__(self) -> None:
        self.runs: list[dict[str, Any]] = []
        self.jobs: dict[int, list[dict[str, Any]]] = {}
        self.artifacts: dict[int, list[dict[str, Any]]] = {}
        self.files: dict[int, bytes] = {}

    def add(self, run: int = 100, names: list[str] | None = None) -> Api:
        self.runs.append(
            {
                "id": run,
                "event": "workflow_dispatch",
                "head_sha": COMMIT,
                "path": ".github/workflows/release-binaries.yml",
                "repository": dict(REPO),
                "head_repository": dict(REPO),
            }
        )
        self.jobs[run], self.artifacts[run] = [], []
        for offset, target in enumerate(t for t in rb.TARGETS if names is None or t.name in names):
            number = run * 100 + offset
            self.jobs[run].append({"name": target.title, "status": "completed", "conclusion": "success"})
            self.files[number] = _zip(target.name, f"{target.name} of run {run}".encode())
            self.artifacts[run].append(
                {
                    "id": number,
                    "name": target.artifact,
                    "expired": False,
                    "digest": "sha256:" + hashlib.sha256(self.files[number]).hexdigest(),
                    "workflow_run": {
                        "id": run,
                        "head_sha": COMMIT,
                        "repository_id": 7,
                        "head_repository_id": 7,
                    },
                }
            )
        return self

    def __call__(self, path: str) -> bytes:
        parts = path.partition("?")[0].split("/")
        assert parts[:4] == ["repos", "acme", "platform", "actions"], path
        if parts[4] == "workflows":
            assert parts[5:] == ["release-binaries.yml", "runs"]
            return json.dumps({"workflow_runs": self.runs}).encode()
        if parts[4] == "artifacts":
            return self.files[int(parts[5])]
        listed = self.jobs if parts[6] == "jobs" else self.artifacts
        return json.dumps({parts[6]: listed[int(parts[5])]}).encode()


def _taken(api: Callable[[str], bytes], out: pathlib.Path | None = None) -> list[str]:
    return sorted(rb.plan(api, REPOSITORY, COMMIT, out)[0])


def test_the_nine_built_ahead_are_taken_and_fetched(tmp_path: pathlib.Path) -> None:
    assert _taken(Api().add(), tmp_path) == sorted(ALL)
    assert (tmp_path / "cli" / MAC).read_bytes() == f"{MAC} of run 100".encode()
    assert len(list((tmp_path / "cli").iterdir())) == 5 and len(list((tmp_path / "outpost").iterdir())) == 4


def test_without_a_build_ahead_everything_is_missing() -> None:
    assert _taken(Api()) == []


BROKEN: dict[str, Callable[[Api], Any]] = {
    "another commit": lambda api: api.runs[0].update(head_sha="b" * 40),
    "a pull request": lambda api: api.runs[0].update(event="pull_request"),
    "a push": lambda api: api.runs[0].update(event="push"),
    "another workflow file": lambda api: api.runs[0].update(path=".github/workflows/cli-binaries-weekly.yml"),
    "a file of the same end": lambda api: api.runs[0].update(path=".github/workflows/x/release-binaries.yml"),
    "a fork": lambda api: api.runs[0].update(head_repository={"id": 8, "full_name": "evil/platform"}),
    "a deleted fork": lambda api: api.runs[0].update(head_repository=None),
    "another repository": lambda api: api.runs[0].update(repository={"id": 8, "full_name": "evil/platform"}),
    "a failed job": lambda api: api.jobs[100][0].update(conclusion="failure"),
    "a cancelled job": lambda api: api.jobs[100][0].update(conclusion="cancelled"),
    "a job still running": lambda api: api.jobs[100][0].update(status="in_progress", conclusion=None),
    "no job of that name": lambda api: api.jobs[100][0].update(name="cli binary (other)"),
    "the job of a called workflow": lambda api: api.jobs[100][0].update(
        name=f"binaries / {rb.TARGETS[0].title}"
    ),
    "an expired artifact": lambda api: api.artifacts[100][0].update(expired=True),
    "no artifact": lambda api: api.artifacts[100].pop(0),
    "no digest": lambda api: api.artifacts[100][0].update(digest=None),
    "an artifact of another run": lambda api: api.artifacts[100][0]["workflow_run"].update(id=99),
    "an artifact of another commit": lambda api: api.artifacts[100][0]["workflow_run"].update(
        head_sha="b" * 40
    ),
    "an artifact from a fork": lambda api: api.artifacts[100][0]["workflow_run"].update(head_repository_id=8),
    "bytes changed on the way": lambda api: api.files.update({10000: _zip(ALL[0], b"other")}),
}


@pytest.mark.parametrize("case", BROKEN)
def test_a_binary_that_misses_one_condition_is_built_again(case: str, tmp_path: pathlib.Path) -> None:
    api = Api().add(names=[ALL[0]])
    assert _taken(copy.deepcopy(api), tmp_path / "whole") == [ALL[0]], "nothing else is wrong"
    BROKEN[case](api)
    assert _taken(api, tmp_path / "broken") == []
    assert not (tmp_path / "broken").exists(), "a refused file is not left where the release takes it"


@pytest.mark.parametrize("names", [["../../evil"], [MAC, "extra"], []])
def test_an_archive_holds_the_expected_file_alone(names: list[str], tmp_path: pathlib.Path) -> None:
    api = Api().add(names=[MAC])
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name in names:
            archive.writestr(name, b"x")
    api.files[10000] = buffer.getvalue()
    api.artifacts[100][0]["digest"] = "sha256:" + hashlib.sha256(api.files[10000]).hexdigest()
    assert _taken(api, tmp_path) == []


def test_one_target_built_alone_completes_a_run_that_lacked_it(tmp_path: pathlib.Path) -> None:
    """The retry: the first run is still going, or failed on the one macOS job nobody picked up."""
    api = Api().add(100).add(101, [MAC])
    lost = next(job for job in api.jobs[100] if MAC in job["name"] and "outpost" not in job["name"])
    lost.update(conclusion="cancelled")
    taken, notes = rb.plan(api, REPOSITORY, COMMIT, tmp_path)
    assert sorted(taken) == sorted(ALL) and notes == []
    assert taken[MAC].run == 101 and {b.run for n, b in taken.items() if n != MAC} == {100}


def test_the_newest_run_wins_and_a_failed_rebuild_leaves_the_older_one() -> None:
    api = Api().add(100, [MAC]).add(101, [MAC])
    assert rb.plan(api, REPOSITORY, COMMIT, None)[0][MAC].run == 101
    api.jobs[101][0].update(conclusion="failure")
    assert rb.plan(api, REPOSITORY, COMMIT, None)[0][MAC].run == 100


def test_what_is_not_taken_says_why() -> None:
    api = Api().add(100, [MAC])
    api.jobs[100][0].update(status="queued", conclusion=None)
    assert rb.plan(api, REPOSITORY, COMMIT, None)[1] == [f"{MAC}: queued in run 100"]


@pytest.mark.parametrize("answer", [b"not json", b"{}", b'{"workflow_runs": [{"id": 1}]}', b"[]"])
def test_an_api_that_does_not_answer_as_documented_means_build_everything(answer: bytes) -> None:
    taken, notes = rb.plan(lambda path: answer, REPOSITORY, COMMIT, None)
    assert taken == {} and len(notes) == 1


def test_a_refused_read_means_build_everything(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    def refused(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        calls.append(args)
        return subprocess.CompletedProcess(args, 1, b"", b"HTTP 403\n::error::x")

    monkeypatch.setattr(rb.subprocess, "run", refused)
    monkeypatch.setattr(rb.time, "sleep", lambda _: None)
    taken, notes = rb.plan(rb.gh_fetch, REPOSITORY, COMMIT, None)
    assert taken == {} and len(calls) == 3
    assert "HTTP 403 ::error::x" in notes[0], "one line: it cannot start a workflow command of its own"


def _outputs(path: pathlib.Path) -> dict[str, str]:
    return dict(line.split("=", 1) for line in path.read_text(encoding="utf-8").splitlines())


def test_the_plan_s_missing_is_the_build_s_only(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    for built, left in ((ALL, []), ([], ALL), ([n for n in ALL if n != MAC], [MAC])):
        output.write_text("", encoding="utf-8")
        api = Api().add(names=built)
        arguments = ["plan", "--commit", COMMIT, "--repository", REPOSITORY, "--out", str(tmp_path / "out")]
        assert rb.main(arguments, fetch=api) == 0
        missing = _outputs(output)["missing"]
        assert rb.main(["matrix", "--only", missing, "--tag", f"v{rb.tree_version()}"]) == 0
        rows = json.loads(_outputs(output)["include"])
        assert [row["name"] for row in rows if row["kind"] != "none"] == left
        assert rows, "GitHub refuses an empty matrix"
        assert all(row["runner"].startswith("ubuntu") for row in rows) or left


def test_a_selection_names_targets_and_nothing_else() -> None:
    assert [t.name for t in rb.select("all")] == ALL
    assert len(rb.select("cli")) == 5 and len(rb.select("outpost")) == 4 and rb.select("none") == []
    for wrong in ("", "tranibor", "all; id", f"{MAC} other", "none all"):
        with pytest.raises(ValueError):
            rb.select(wrong)


def test_the_targets_are_the_ones_the_release_sums() -> None:
    spec = importlib.util.spec_from_file_location("release", ROOT / "tools" / "cli_binary" / "release.py")
    assert spec is not None and spec.loader is not None
    release = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(release)
    for kind, names in release.KINDS.items():
        assert {t.name for t in rb.TARGETS if t.kind == kind} == set(names)


def test_a_tag_that_is_not_the_commit_s_version_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    version = rb.tree_version()
    assert rb.expected_version("") == rb.expected_version(f"v{version}") == version
    assert rb.main(["matrix", "--only", "all", "--tag", "v0.0.1"]) == 1
    assert "'v0.0.1' is not the version of this commit" in capsys.readouterr().err


@pytest.mark.parametrize("commit", ["main", "a" * 39, "A" * 40, f"{COMMIT}&event=push"])
def test_only_a_full_commit_is_looked_up(commit: str) -> None:
    with pytest.raises(SystemExit):
        rb.main(["plan", "--commit", commit, "--repository", REPOSITORY], fetch=Api())

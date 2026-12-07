"""`release.py --kind outpost` (S89-26b): the manifest `tranibor local up` reads, for the runner's four
files."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("release_under_test", ROOT / "tools/cli_binary/release.py")
assert SPEC and SPEC.loader
release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release)

FORMER = "chore" + "gos"
FOUR = {
    "tranibor-outpost-linux-x86_64": ("linux", "x86_64"),
    "tranibor-outpost-linux-arm64": ("linux", "arm64"),
    "tranibor-outpost-macos-arm64": ("macos", "arm64"),
    "tranibor-outpost-macos-x86_64": ("macos", "x86_64"),
}


def _bundle(directory: pathlib.Path, names: list[str] | None = None) -> None:
    for name in names or list(FOUR):
        (directory / name).write_bytes(name.encode())


def test_the_runner_kind_lists_the_four_files_in_the_clis_shape(tmp_path: pathlib.Path) -> None:
    _bundle(tmp_path)
    doc = release.write(tmp_path, "1.2.3", kind="outpost")
    assert json.loads((tmp_path / "manifest.json").read_text()) == doc
    assert doc["version"] == "1.2.3"
    assert {e["name"]: (e["os"], e["arch"]) for e in doc["files"]} == FOUR
    for entry in doc["files"]:
        assert set(entry) == {"name", "os", "arch", "sha256", "size"}
        assert entry["sha256"] == hashlib.sha256(entry["name"].encode()).hexdigest()
        assert entry["size"] == len(entry["name"])
    sums = (tmp_path / "SHA256SUMS").read_text().splitlines()
    assert len(sums) == 4 and not any(FORMER in line for line in sums), "no former names for the runner"


def test_the_runner_release_refuses_a_missing_file_and_never_lists_windows(tmp_path: pathlib.Path) -> None:
    _bundle(tmp_path, list(FOUR)[:3])
    with pytest.raises(ValueError, match="binaries missing"):
        release.write(tmp_path, "1.2.3", kind="outpost")
    _bundle(tmp_path)
    (tmp_path / "tranibor-outpost-windows-x86_64.exe").write_bytes(b"x")
    names = {e["name"] for e in release.write(tmp_path, "1.2.3", kind="outpost")["files"]}
    assert names == set(FOUR), "a Windows file in the directory is not in the manifest"


def test_the_cli_kind_is_unchanged_and_ignores_the_runner(tmp_path: pathlib.Path) -> None:
    _bundle(tmp_path)
    with pytest.raises(ValueError, match="binaries missing"):
        release.write(tmp_path, "1.2.3")  # the five of the CLI are not there: the default kind is the CLI's


def test_the_command_line_takes_the_kind(tmp_path: pathlib.Path) -> None:
    _bundle(tmp_path)
    done = subprocess.run(
        [
            sys.executable,
            str(ROOT / "tools/cli_binary/release.py"),
            str(tmp_path),
            "--version",
            "1.2.3",
            "--kind",
            "outpost",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert len(json.loads((tmp_path / "manifest.json").read_text())["files"]) == 4

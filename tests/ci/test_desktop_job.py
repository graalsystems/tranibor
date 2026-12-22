# SPDX-License-Identifier: Apache-2.0
"""The desktop app's tests run in CI on the three systems it ships for (S89-48, ADR 0243 section 10).

An application nobody builds is not checked: the job runs on the app and on the status schema it reads,
runs the Rust tests on Linux, macOS and Windows, and the gate waits for it."""

from __future__ import annotations

import pathlib

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
CI = ROOT / ".github" / "workflows" / "ci.yml"


def _workflow() -> dict:  # type: ignore[type-arg]
    return yaml.safe_load(CI.read_text(encoding="utf-8"))


def test_the_job_runs_on_the_app_and_on_the_schema_it_reads() -> None:
    (step,) = [s for s in _workflow()["jobs"]["changes"]["steps"] if s.get("id") == "filter"]
    filters = yaml.safe_load(step["with"]["filters"])
    assert set(filters["desktop"]) >= {
        "apps/desktop/**",
        "packages/contracts/schemas/local-status.schema.json",
        "packages/contracts/schemas/outpost-personal-enrol.schema.json",
        "packages/contracts/schemas/outpost-policy.schema.json",
    }
    job = _workflow()["jobs"]["desktop"]
    assert job["if"] == "needs.changes.outputs.desktop == 'true' || needs.changes.outputs.full == 'true'"
    assert _workflow()["jobs"]["changes"]["outputs"]["desktop"] == "${{ steps.filter.outputs.desktop }}"


def test_it_runs_the_rust_tests_on_the_three_systems_with_the_lockfile() -> None:
    job = _workflow()["jobs"]["desktop"]
    assert set(job["strategy"]["matrix"]["os"]) == {"ubuntu-latest", "macos-latest", "windows-latest"}
    runs = [s["run"] for s in job["steps"] if "run" in s]
    assert "cargo test --locked" in runs
    assert any(r.startswith("cargo clippy --locked") and "-D warnings" in r for r in runs)


def test_the_gate_waits_for_it() -> None:
    assert "desktop" in _workflow()["jobs"]["ci-ok"]["needs"]


def test_the_lockfile_is_committed_beside_the_manifest() -> None:
    assert (ROOT / "apps/desktop/src-tauri/Cargo.lock").is_file()


def test_the_window_shell_is_type_checked_on_every_system() -> None:
    # `cargo test` never builds main.rs (feature `app`); without this step it could rot unseen. Linux gets the
    # WebView libraries first.
    steps = _workflow()["jobs"]["desktop"]["steps"]
    (check,) = [s for s in steps if s.get("run") == "cargo check --locked --features app"]
    assert "if" not in check, "every system of the matrix compiles main.rs"
    (libs,) = [s for s in steps if "libwebkit2gtk-4.1-dev" in s.get("run", "")]
    assert libs["if"] == "runner.os == 'Linux'"
    assert steps.index(libs) < steps.index(check)


def test_the_shell_check_finds_its_sidecar_placeholders_first() -> None:
    # `build.rs` panics when a declared `externalBin` file is missing and `binaries/` is not committed (the
    # release job places the real ones, S89-50): without placeholders the type check is red on every run.
    steps = _workflow()["jobs"]["desktop"]["steps"]
    names = [s.get("run") for s in steps]
    check = names.index("cargo check --locked --features app")
    placeholders = [
        (i, s)
        for i, s in enumerate(steps)
        if "run" in s and "binaries/" in s["run"] and "rustc -vV" in s["run"]
    ]
    assert placeholders, "no step creates the sidecar placeholders"
    index, step = placeholders[0]
    assert index < check
    assert step["shell"] == "bash"  # the Windows runner's default shell is PowerShell
    for sidecar in ("tranibor", "tranibor-outpost"):
        assert f"binaries/{sidecar}-" in step["run"]
    assert ".exe" in step["run"]
    # it must run wherever the check runs (a stricter `if` would leave the check without them)
    assert step.get("if") in (None, "runner.os == 'Windows'")

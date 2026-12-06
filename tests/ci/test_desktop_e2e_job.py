# SPDX-License-Identifier: Apache-2.0
"""The desktop app is driven through its real window in CI (S89-49, ADR 0243 section 10).

A window shell that only type-checks has never been run: three of its fixes (a link that starts the app, the
console re-opened, the window label the commands see) were left to this job. It runs the app under
`tauri-driver`, on Linux against a real container engine, on Windows against a fake CLI, and on macOS it
builds the shell and runs the Rust tests (the system's WebView has no driver the runners offer)."""

from __future__ import annotations

import json
import pathlib
import re

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
CI = ROOT / ".github" / "workflows" / "ci.yml"
E2E = ROOT / "apps" / "desktop" / "e2e"


def _workflow() -> dict:  # type: ignore[type-arg]
    return yaml.safe_load(CI.read_text(encoding="utf-8"))


def _job(name: str) -> dict:  # type: ignore[type-arg]
    return _workflow()["jobs"][name]


def _runs(job: dict) -> str:  # type: ignore[type-arg]
    return "\n".join(s["run"] for s in job["steps"] if "run" in s)


def test_the_spec_and_its_driver_are_where_the_plan_names_them() -> None:
    assert (E2E / "first-launch.spec.ts").is_file()
    assert (E2E / "wdio.conf.ts").is_file()
    assert (E2E / "pnpm-lock.yaml").is_file()
    dependencies = json.loads((E2E / "package.json").read_text(encoding="utf-8"))["devDependencies"]
    assert "webdriverio" in dependencies, "the driver of Tauri is a Rust tool the job installs, not a package"


def test_linux_drives_the_app_against_a_real_engine_and_the_owners_console() -> None:
    job = _job("desktop-e2e-linux")
    assert job["runs-on"] == "ubuntu-latest"
    runs = _runs(job)
    # WebKitGTK and its driver, the driver of Tauri, a display and a session bus (the single-instance plugin).
    assert "webkit2gtk-driver" in runs and "libwebkit2gtk-4.1-dev" in runs
    assert re.search(r"cargo install tauri-driver --locked --version \d+\.\d+\.\d+", runs)
    assert re.search(r"cargo install tauri-cli --locked --version \d+\.\d+\.\d+", runs)
    assert "xvfb-run" in runs and "dbus-run-session" in runs
    # Images from this tree, named by digest in the CLI's own manifest BEFORE the CLI binary is built, the
    # runner's binary bundled in the API image (the app's sidecar IS the file the stack serves).
    order = [
        runs.index(token)
        for token in (
            "--target outpost",
            "release.py dist/outpost",
            "personal_install_check.py images",
            "personal_install_check.py manifest",
            "cargo tauri build --debug --no-bundle",
            "pnpm test",
        )
    ]
    order.insert(4, re.search(r"build\.py --manylinux$", runs, re.M).start())  # type: ignore[union-attr]
    assert order == sorted(order), "the manifest names the images before the CLI that reads it is built"
    assert "DESKTOP_E2E_MODE: real" in yaml.dump(job) or job["env"]["DESKTOP_E2E_MODE"] == "real"


def test_linux_waits_for_the_personal_install_to_be_ready() -> None:
    # It needs what the personal-install job does (the starter and a runner manifest); until the
    # repository variable says so it is skipped, which the gate accepts and a failure it does not (ADR 0099).
    assert "vars.PERSONAL_INSTALL_READY == 'true'" in _job("desktop-e2e-linux")["if"]
    assert "desktop-e2e-linux" in _job("ci-ok")["needs"]


def test_windows_drives_the_ui_with_a_fake_cli() -> None:
    job = _job("desktop-e2e-windows")
    assert job["runs-on"] == "windows-latest"
    runs = _runs(job)
    assert "--example tranibor_fake_cli" in runs, "the fake CLI is built from the crate"
    assert re.search(r"cargo install tauri-driver --locked --version \d+\.\d+\.\d+", runs)
    assert "msedgedriver" in runs.lower()
    assert "cargo tauri build --debug --no-bundle" in runs
    assert job["env"]["DESKTOP_E2E_MODE"] == "fake"
    assert "desktop-e2e-windows" in _job("ci-ok")["needs"]


def test_macos_builds_the_shell_and_runs_the_rust_tests_and_says_it_does_not_drive_it() -> None:
    job = _job("desktop")
    steps = job["steps"]
    (build,) = [s for s in steps if s.get("run") == "cargo build --locked --features app"]
    assert build["if"] == "runner.os == 'macOS'"
    assert "cargo test --locked" in [s.get("run") for s in steps]
    # Said in the workflow, where a reader of the job finds it, and not only in a status row.
    assert "macOS" in CI.read_text(encoding="utf-8").split("cargo build --locked --features app")[0][-900:]
    assert "not driven" in CI.read_text(encoding="utf-8")


def test_the_jobs_run_when_the_app_or_its_driver_changes() -> None:
    (step,) = [s for s in _job("changes")["steps"] if s.get("id") == "filter"]
    filters = yaml.safe_load(step["with"]["filters"])
    assert "apps/desktop/**" in filters["desktop"]
    # Linux also runs the stack and the CLI the app starts: a change of either changes this test's subject.
    assert set(filters["desktop"]) <= set(filters["desktop-e2e"])
    assert {"packages/cli/**", "packages/outpost/**", "docker/**", "tools/personal_install_check.py"} <= set(
        filters["desktop-e2e"]
    )
    assert "needs.changes.outputs.desktop-e2e == 'true'" in _job("desktop-e2e-linux")["if"]
    assert "needs.changes.outputs.desktop == 'true'" in _job("desktop-e2e-windows")["if"]
    outputs = _job("changes")["outputs"]
    assert outputs["desktop-e2e"] == "${{ steps.filter.outputs.desktop-e2e }}"


def test_a_failed_run_leaves_what_was_on_the_screen_and_the_stack_is_torn_down() -> None:
    linux = _job("desktop-e2e-linux")
    uploads = [s for s in linux["steps"] if str(s.get("uses", "")).startswith("actions/upload-artifact")]
    assert uploads and all(s["if"] == "failure()" for s in uploads)
    teardown = [s for s in linux["steps"] if "local down" in s.get("run", "")]
    assert teardown and teardown[-1]["if"] == "always()"

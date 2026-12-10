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


def _typechecked_before_the_run(runs: str) -> None:
    assert "pnpm typecheck" in runs, "the specs are type-checked"
    assert runs.index("pnpm typecheck") < runs.index("pnpm test"), (
        "the specs are type-checked before they run"
    )


def test_the_spec_and_its_driver_are_where_the_plan_names_them() -> None:
    assert (E2E / "first-launch.spec.ts").is_file()
    assert (E2E / "wdio.conf.ts").is_file()
    assert (E2E / "pnpm-lock.yaml").is_file()
    dependencies = json.loads((E2E / "package.json").read_text(encoding="utf-8"))["devDependencies"]
    assert "webdriverio" in dependencies, "the driver of Tauri is a Rust tool the job installs, not a package"


def test_linux_drives_the_app_against_a_real_engine_and_the_owners_console() -> None:
    job = _job("desktop-e2e-linux")
    # WebKitGTK's driver package exists on 24.04; 26.04 (`ubuntu-latest` from 2026-11-29) replaced it and apt
    # refused it.
    assert job["runs-on"] == "ubuntu-24.04"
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
    # The wiring the story claims: the API image serves THE runner binary (a one-file, partial release).
    (images,) = [line for line in runs.splitlines() if "personal_install_check.py images" in line]
    assert re.search(r"--outpost-dir dist/outpost\b", images)
    (release,) = [line for line in runs.splitlines() if "release.py dist/outpost" in line]
    assert "--kind outpost" in release and "--partial" in release
    # Both sidecars under the names `tauri build` looks for (externalBin plus the target triple).
    assert re.search(r"tranibor-linux-x86_64\s+binaries/tranibor-x86_64-unknown-linux-gnu$", runs, re.M)
    assert re.search(
        r"tranibor-outpost-linux-x86_64\s+binaries/tranibor-outpost-x86_64-unknown-linux-gnu$", runs, re.M
    )
    _typechecked_before_the_run(runs)


def test_linux_waits_for_its_own_switch() -> None:
    # It needs what the personal-install job does (the starter and a runner manifest), and it still failed in
    # the app once that job reached `done` (S89-49): until its own repository variable says so it is skipped,
    # which the gate accepts and a failure it does not (ADR 0099). The personal installation's switch does not
    # start it.
    condition = _job("desktop-e2e-linux")["if"]
    assert "vars.DESKTOP_E2E_LINUX_READY == 'true'" in condition
    assert "PERSONAL_INSTALL_READY" not in condition
    assert "desktop-e2e-linux" in _job("ci-ok")["needs"]


def test_windows_waits_until_a_real_run_has_attached_the_driver() -> None:
    # Every hosted run failed in every spec: msedgedriver could not attach to the app's WebView2
    # ("DevToolsActivePort file doesn't exist"), again on main's run 48294789853 once PERSONAL_INSTALL_READY
    # was set. The cause is not known without a Windows machine, so it has its own switch (skipped, which the
    # gate accepts; a failure it does not, ADR 0099), and the personal installation's does not start it.
    condition = _job("desktop-e2e-windows")["if"]
    assert "vars.DESKTOP_E2E_WINDOWS_READY == 'true'" in condition
    assert "PERSONAL_INSTALL_READY" not in condition


def test_windows_drives_the_ui_with_a_fake_cli() -> None:
    job = _job("desktop-e2e-windows")
    assert job["runs-on"] == "windows-latest"
    runs = _runs(job)
    assert "--example tranibor_fake_cli" in runs, "the fake CLI is built from the crate"
    assert re.search(r"cargo install tauri-driver --locked --version \d+\.\d+\.\d+", runs)
    assert "msedgedriver" in runs.lower()
    assert "cargo tauri build --debug --no-bundle" in runs
    # The fake is built, copied under both sidecar names, and only then is the app built.
    build = runs.index("--example tranibor_fake_cli")
    first = runs.index("binaries\\tranibor-x86_64-pc-windows-msvc.exe")
    second = runs.index("binaries\\tranibor-outpost-x86_64-pc-windows-msvc.exe")
    assert build < first < runs.index("cargo tauri build --debug --no-bundle")
    assert build < second < runs.index("cargo tauri build --debug --no-bundle")
    assert "pnpm test:support" in runs, "the stub console's ticket behaviour has its own test"
    _typechecked_before_the_run(runs)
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


def test_the_shell_is_built_only_once_the_sidecars_it_declares_exist() -> None:
    # `tauri.conf.json` declares `externalBin` and `binaries/` is not committed: tauri-build panics without
    # the files. A build is not a launch, so placeholders do; they must exist before each step that builds it.
    conf = json.loads(
        (ROOT / "apps" / "desktop" / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8")
    )
    declared = {pathlib.PurePosixPath(path).name for path in conf["bundle"]["externalBin"]}
    assert declared == {"tranibor", "tranibor-outpost"}
    steps = _job("desktop")["steps"]
    (placeholders,) = [s for s in steps if "binaries" in s.get("run", "") and "touch" in s.get("run", "")]
    assert placeholders.get("if") is None, "the macOS build and the Windows check both need them"
    assert "rustc -vV" in placeholders["run"], "the names carry the host's target triple"
    for name in declared:
        assert name in placeholders["run"]
    assert "exe" in placeholders["run"], "on Windows the sidecars are `.exe`"
    for step in steps:
        if "--features app" in step.get("run", ""):
            assert steps.index(placeholders) < steps.index(step), step.get("name", step["run"])

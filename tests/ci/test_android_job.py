# SPDX-License-Identifier: Apache-2.0
"""The phone app is built and tested in CI like the console and the editor (ADR 0193, S81-07).

A third application is only checked if a job runs it: the job must run on its own changes and on the REST
contract its Kotlin types are written against, run Android lint, the unit suite and the release build, keep
the APK, and be one of the jobs the gate waits for. The release's signing is the build file's: it signs
only when the operator's four variables are all present, and never with a debug key.
"""

from __future__ import annotations

import os
import pathlib
import shutil
import subprocess

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
CI = ROOT / ".github" / "workflows" / "ci.yml"
APP = ROOT / "apps" / "android"
APKS = [
    "apps/android/app/build/outputs/apk/release/*.apk",
    "apps/android/phone/build/outputs/apk/store/release/*.apk",
    "apps/android/phone/build/outputs/apk/direct/release/*.apk",
]
PERMISSIONS_STEP = "the store build asks for no message or call permission"


def _workflow() -> dict:  # type: ignore[type-arg]
    return yaml.safe_load(CI.read_text(encoding="utf-8"))


def _filters() -> dict:  # type: ignore[type-arg]
    (step,) = [s for s in _workflow()["jobs"]["changes"]["steps"] if s.get("id") == "filter"]
    return yaml.safe_load(step["with"]["filters"])


def test_the_job_runs_on_the_app_and_on_the_contract_it_is_written_against() -> None:
    assert set(_filters()["android"]) >= {"apps/android/**", "packages/contracts/openapi.yaml"}
    job = _workflow()["jobs"]["android"]
    assert job["if"] == "needs.changes.outputs.android == 'true' || needs.changes.outputs.full == 'true'"
    assert _workflow()["jobs"]["changes"]["outputs"]["android"] == "${{ steps.filter.outputs.android }}"


def test_the_job_lints_tests_and_builds_the_release_with_the_pinned_toolchain() -> None:
    steps = _workflow()["jobs"]["android"]["steps"]
    runs = [s["run"] for s in steps if "run" in s]
    assert runs[0] == "./gradlew --no-daemon lint test assembleRelease"
    # the build, the permissions of the `store` APK, then the dry run of the release (test_phone_release.py)
    assert len(runs) == 3
    (java,) = [s for s in steps if s.get("uses", "").startswith("actions/setup-java@")]
    assert java["with"]["java-version"] == 17
    assert any(s.get("uses", "").startswith("gradle/actions/setup-gradle@") for s in steps)


def test_the_job_keeps_the_three_apk_files() -> None:
    steps = _workflow()["jobs"]["android"]["steps"]
    (kept,) = [s for s in steps if s.get("with", {}).get("name") == "tranibor-android"]
    assert kept["with"]["path"].split() == APKS
    assert "if" not in kept


def test_the_three_modules_are_in_the_build() -> None:
    settings = (APP / "settings.gradle.kts").read_text(encoding="utf-8")
    for module in ("shared", "app", "phone"):
        assert f'include(":{module}")' in settings
    phone = (APP / "phone" / "build.gradle.kts").read_text(encoding="utf-8")
    assert 'applicationId = "systems.graal.tranibor.phone"' in phone
    assert 'create("store")' in phone and 'create("direct")' in phone


def _check_permissions(tmp_path: pathlib.Path, permissions: list[str]) -> subprocess.CompletedProcess[str]:
    """Runs the job's step as the runner does (`bash -e`), with an `aapt2` that dumps [permissions]."""
    (step,) = [s for s in _workflow()["jobs"]["android"]["steps"] if s.get("name") == PERMISSIONS_STEP]
    tool = tmp_path / "sdk" / "build-tools" / "37.0.0" / "aapt2"
    tool.parent.mkdir(parents=True)
    lines = ["package: systems.graal.tranibor.phone", *(f"uses-permission: name='{p}'" for p in permissions)]
    tool.write_text("#!/bin/sh\ncat <<'EOF'\n" + "\n".join(lines) + "\nEOF\n", encoding="utf-8")
    tool.chmod(0o755)
    apk = tmp_path / "phone" / "build" / "outputs" / "apk" / "store" / "release"
    apk.mkdir(parents=True)
    (apk / "phone-store-release-unsigned.apk").write_bytes(b"")
    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("no bash")
    env = {**os.environ, "ANDROID_HOME": str(tmp_path / "sdk")}
    command = [bash, "-e", "-c", step["run"]]
    return subprocess.run(command, cwd=tmp_path, env=env, capture_output=True, text=True, check=False)


def test_the_store_build_passes_with_no_message_or_call_permission(tmp_path: pathlib.Path) -> None:
    done = _check_permissions(
        tmp_path, ["android.permission.INTERNET", "android.permission.FOREGROUND_SERVICE_MICROPHONE"]
    )
    assert done.returncode == 0, done.stdout + done.stderr


@pytest.mark.parametrize(
    "permission",
    [
        "SEND_SMS",
        "RECEIVE_SMS",
        "READ_SMS",
        "RECEIVE_MMS",
        "RECEIVE_WAP_PUSH",
        "READ_CALL_LOG",
        "CALL_PHONE",
        "READ_PHONE_STATE",
        "PROCESS_OUTGOING_CALLS",
        "ANSWER_PHONE_CALLS",
    ],
)
def test_the_store_build_fails_on_a_message_or_call_permission(
    tmp_path: pathlib.Path, permission: str
) -> None:
    done = _check_permissions(tmp_path, ["android.permission.INTERNET", f"android.permission.{permission}"])
    assert done.returncode != 0
    assert permission in done.stdout + done.stderr


def test_the_gate_waits_for_it() -> None:
    assert "android" in _workflow()["jobs"]["ci-ok"]["needs"]


def test_the_make_target_runs_the_same_three_tasks() -> None:
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    assert "cd apps/android && ./gradlew lint test assembleRelease" in makefile


def test_the_wrapper_is_pinned_to_a_checksum() -> None:
    props = (APP / "gradle" / "wrapper" / "gradle-wrapper.properties").read_text(encoding="utf-8")
    assert "distributionSha256Sum=" in props
    assert "-bin.zip" in props


def test_the_release_signs_only_with_the_operators_variables_and_never_with_a_debug_key() -> None:
    for application in ("app", "phone"):
        build = (APP / application / "build.gradle.kts").read_text(encoding="utf-8")
        for variable in (
            "ANDROID_KEYSTORE_BASE64",
            "ANDROID_KEYSTORE_PASSWORD",
            "ANDROID_KEY_ALIAS",
            "ANDROID_KEY_PASSWORD",
        ):
            assert f'System.getenv("{variable}")' in build
        assert 'signingConfigs.getByName("debug")' not in build
    assert not list(APP.rglob("*.jks")) and not list(APP.rglob("*.keystore"))

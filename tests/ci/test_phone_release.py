# SPDX-License-Identifier: Apache-2.0
"""A release makes the two builds of the phone application, with their digests and what each may do (S112-57).

`tools/android/release.sh` is run for real against a stand-in Gradle and a stand-in Android SDK, in a copy of
the tree: what it names, what it refuses and what it writes are read from its files. The jobs that call it are
read from the workflows. No APK is built here; the `android` job of CI builds the real ones, unsigned.
"""

from __future__ import annotations

import hashlib
import os
import pathlib
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools" / "android"
PHONE = ROOT / "apps" / "android" / "phone"
WORKFLOWS = ROOT / ".github" / "workflows"
FLAVOURS = ("store", "direct")
KEY = {
    "ANDROID_KEYSTORE_BASE64": "bm90IGEga2V5c3RvcmU=",  # gitleaks:allow
    "ANDROID_KEYSTORE_PASSWORD": "not-a-password",  # gitleaks:allow
    "ANDROID_KEY_ALIAS": "tranibor",
    "ANDROID_KEY_PASSWORD": "not-a-password",  # gitleaks:allow
}
CERTIFICATE = "ab" * 32


def _listed(flavour: str) -> list[str]:
    lines = (TOOLS / f"permissions-{flavour}.txt").read_text(encoding="utf-8").splitlines()
    return [line for line in lines if line and not line.startswith("#")]


# --- the stand-ins ---


def _executable(path: pathlib.Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/usr/bin/env bash\nset -eu\n" + body, encoding="utf-8")
    path.chmod(0o755)


def _tree(tmp_path: pathlib.Path, permissions: dict[str, list[str]] | None = None) -> pathlib.Path:
    """A repository of just what the script reads, whose `gradlew` writes the files a build writes."""
    tree = tmp_path / "tree"
    shutil.copytree(TOOLS, tree / "tools" / "android")
    _executable(
        tree / "apps" / "android" / "gradlew",
        'echo "$@" >> gradle.args\n'
        'suffix=""; [ -n "${ANDROID_KEYSTORE_BASE64:-}" ] || suffix="-unsigned"\n'
        "for f in store direct; do\n"
        "  d=phone/build/outputs/apk/$f/release; mkdir -p $d\n"
        '  echo "apk of $f$suffix" > $d/phone-$f-release$suffix.apk\n'
        "done\n"
        "mkdir -p phone/build/outputs/bundle/storeRelease\n"
        "echo bundle > phone/build/outputs/bundle/storeRelease/phone-store-release.aab\n"
        "mkdir -p phone/build/signing; echo key > phone/build/signing/release.jks\n",
    )
    dumped = permissions or {f: _listed(f) for f in FLAVOURS}
    sdk = tmp_path / "sdk" / "build-tools" / "37.0.0"
    cases = "".join(
        f"  *{flavour}*) cat <<'EOF'\npackage: systems.graal.tranibor.phone\n"
        + "".join(f"uses-permission: name='{name}'\n" for name in names)
        + "EOF\n  ;;\n"
        for flavour, names in dumped.items()
    )
    _executable(sdk / "aapt2", f'case "$(cat "$3")" in\n{cases}esac\n')
    _executable(sdk / "apksigner", f"echo 'Signer #1 certificate SHA-256 digest: {CERTIFICATE}'\n")
    return tree


def _release(
    tmp_path: pathlib.Path,
    tree: pathlib.Path,
    *args: str,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("no bash")
    clean = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith(("ANDROID_", "TRANIBOR_PHONE", "GITHUB_"))
    }
    clean["ANDROID_HOME"] = str(tmp_path / "sdk")
    clean["GITHUB_OUTPUT"] = str(tmp_path / "outputs")
    command = [bash, str(tree / "tools" / "android" / "release.sh"), *args]
    return subprocess.run(command, env={**clean, **(env or {})}, capture_output=True, text=True, check=False)


def _made(out: pathlib.Path) -> set[str]:
    return {path.name for path in out.iterdir()}


# --- the script ---


def test_without_a_key_the_two_files_are_unsigned_and_it_says_so(tmp_path: pathlib.Path) -> None:
    out = tmp_path / "out"
    done = _release(tmp_path, _tree(tmp_path), "--version", "1.2.3", "--out", str(out))
    assert done.returncode == 0, done.stdout + done.stderr
    assert _made(out) == {
        "tranibor-phone-store-1.2.3-unsigned.apk",
        "tranibor-phone-direct-1.2.3-unsigned.apk",
        "tranibor-phone-store-1.2.3-unsigned.aab",
        "tranibor-phone-SHA256SUMS",
        "phone-release.md",
    }
    assert "UNSIGNED" in done.stdout
    assert "UNSIGNED" in (out / "phone-release.md").read_text(encoding="utf-8")
    assert (tmp_path / "outputs").read_text(encoding="utf-8") == "signed=false\n"


def test_with_the_key_the_files_are_signed_and_the_certificate_is_said(tmp_path: pathlib.Path) -> None:
    out = tmp_path / "out"
    tree = _tree(tmp_path)
    done = _release(tmp_path, tree, "--version", "1.2.3", "--out", str(out), env=KEY)
    assert done.returncode == 0, done.stdout + done.stderr
    assert {n for n in _made(out) if n.endswith((".apk", ".aab"))} == {
        "tranibor-phone-store-1.2.3.apk",
        "tranibor-phone-direct-1.2.3.apk",
        "tranibor-phone-store-1.2.3.aab",
    }
    notes = (out / "phone-release.md").read_text(encoding="utf-8")
    assert CERTIFICATE in notes and "UNSIGNED" not in notes
    assert (tmp_path / "outputs").read_text(encoding="utf-8") == "signed=true\n"
    # The keystore the build wrote from the variable does not outlive the script.
    assert not (tree / "apps" / "android" / "phone" / "build" / "signing").exists()


def test_the_page_lists_each_file_with_its_digest_and_its_permissions(tmp_path: pathlib.Path) -> None:
    out = tmp_path / "out"
    done = _release(tmp_path, _tree(tmp_path), "--version", "1.2.3", "--out", str(out), env=KEY)
    assert done.returncode == 0, done.stdout + done.stderr
    notes = (out / "phone-release.md").read_text(encoding="utf-8")
    sums = (out / "tranibor-phone-SHA256SUMS").read_text(encoding="utf-8")
    for flavour in FLAVOURS:
        name = f"tranibor-phone-{flavour}-1.2.3.apk"
        digest = hashlib.sha256((out / name).read_bytes()).hexdigest()
        assert f"{digest}  {name}" in sums
        section = notes.split(f"#### {name}", 1)[1].split("#### ", 1)[0]
        assert digest in section
        for permission in _listed(flavour):
            assert f"- `{permission}`" in section


def test_the_version_of_the_tag_is_the_version_of_the_application(tmp_path: pathlib.Path) -> None:
    tree = _tree(tmp_path)
    args = ("--version", "0.34.10", "--out", str(tmp_path / "out"), "--", "--max-workers=2")
    done = _release(tmp_path, tree, *args)
    assert done.returncode == 0, done.stdout + done.stderr
    asked = (tree / "apps" / "android" / "gradle.args").read_text(encoding="utf-8").split()
    assert "-Ptranibor.versionName=0.34.10" in asked
    assert "-Ptranibor.versionCode=3410" in asked
    assert "--max-workers=2" in asked
    for task in ("assembleStoreRelease", "assembleDirectRelease", "bundleStoreRelease"):
        assert f":phone:{task}" in asked


@pytest.mark.parametrize("version", ["", "0.0.0", "1.2", "v1.2.3", "1.100.0", "1.2.100", "1.2.3;true"])
def test_a_version_an_update_cannot_order_is_refused(tmp_path: pathlib.Path, version: str) -> None:
    tree = _tree(tmp_path)
    done = _release(tmp_path, tree, "--version", version, "--out", str(tmp_path / "out"))
    assert done.returncode != 0
    assert not (tree / "apps" / "android" / "gradle.args").exists()


def test_part_of_a_key_is_refused_before_anything_is_built(tmp_path: pathlib.Path) -> None:
    tree = _tree(tmp_path)
    some = {k: KEY[k] for k in ("ANDROID_KEYSTORE_BASE64", "ANDROID_KEY_ALIAS")}
    done = _release(tmp_path, tree, "--version", "1.2.3", "--out", str(tmp_path / "out"), env=some)
    assert done.returncode != 0
    for missing in ("ANDROID_KEYSTORE_PASSWORD", "ANDROID_KEY_PASSWORD"):
        assert missing in done.stderr
    assert "docs/app-phone.md" in done.stderr
    assert not (tree / "apps" / "android" / "gradle.args").exists()


@pytest.mark.parametrize("flavour", FLAVOURS)
@pytest.mark.parametrize("change", ["one more", "one less"])
def test_a_permission_that_is_not_in_the_list_of_the_repository_stops_the_release(
    tmp_path: pathlib.Path, flavour: str, change: str
) -> None:
    permissions = {f: _listed(f) for f in FLAVOURS}
    name = "android.permission.READ_SMS" if change == "one more" else permissions[flavour][0]
    if change == "one more":
        permissions[flavour] = [*permissions[flavour], name]
    else:
        permissions[flavour] = permissions[flavour][1:]
    tree = _tree(tmp_path, permissions)
    done = _release(tmp_path, tree, "--version", "1.2.3", "--out", str(tmp_path / "o"))
    assert done.returncode != 0
    assert name in done.stdout + done.stderr
    assert f"permissions-{flavour}.txt" in done.stderr


def test_a_file_of_an_earlier_build_is_never_released(tmp_path: pathlib.Path) -> None:
    """A signed file left by a build before must not be picked up by a build without the key."""
    tree = _tree(tmp_path)
    out = tmp_path / "out"
    stale = tree / "apps" / "android" / "phone" / "build" / "outputs" / "apk" / "store" / "release"
    stale.mkdir(parents=True)
    (stale / "phone-store-release.apk").write_bytes(b"an earlier build")
    out.mkdir()
    (out / "tranibor-phone-store-1.0.0.apk").write_bytes(b"an earlier release")
    done = _release(tmp_path, tree, "--version", "1.2.3", "--out", str(out))
    assert done.returncode == 0, done.stdout + done.stderr
    assert "tranibor-phone-store-1.0.0.apk" not in _made(out)
    assert not (stale / "phone-store-release.apk").exists()


# --- the lists of the repository ---


def _declared(manifest: pathlib.Path) -> set[str]:
    android = "{http://schemas.android.com/apk/res/android}name"
    return {node.attrib[android] for node in ET.parse(manifest).getroot().iter("uses-permission")}


def test_the_lists_hold_every_permission_the_manifests_declare() -> None:
    main = _declared(PHONE / "src" / "main" / "AndroidManifest.xml")
    assert main <= set(_listed("store")), "a permission of the main manifest is missing from the store list"
    assert set(_listed("store")) <= set(_listed("direct"))
    for flavour in FLAVOURS:
        own = PHONE / "src" / flavour / "AndroidManifest.xml"
        if own.exists():
            assert _declared(own) <= set(_listed(flavour))
        assert _listed(flavour) == sorted(set(_listed(flavour)))


def test_the_store_list_holds_no_message_or_call_permission() -> None:
    for name in _listed("store"):
        short = name.rsplit(".", 1)[-1]
        assert not any(word in short for word in ("SMS", "MMS", "WAP_PUSH", "CALL", "READ_PHONE_")), name


# --- the jobs ---


def _jobs(name: str) -> dict:  # type: ignore[type-arg]
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))["jobs"]


def test_ci_runs_the_release_without_a_key_and_keeps_what_it_made() -> None:
    jobs = _jobs("ci.yml")
    steps = jobs["android"]["steps"]
    (run,) = [s for s in steps if "tools/android/release.sh" in s.get("run", "")]
    assert run["working-directory"] == "."
    assert "secrets." not in yaml.safe_dump(jobs["android"])
    (kept,) = [s for s in steps if s.get("with", {}).get("name") == "tranibor-phone"]
    assert kept["with"]["path"] == "dist/phone/*"
    (changes,) = [s for s in jobs["changes"]["steps"] if s.get("id") == "filter"]
    assert "tools/android/**" in yaml.safe_load(changes["with"]["filters"])["android"]


def test_the_release_builds_with_the_key_and_the_hosts_of_the_repository() -> None:
    job = _jobs("release.yml")["phone-app"]
    assert job["needs"] == "tag-version"
    assert job["permissions"] == {"contents": "read"}
    (build,) = [s for s in job["steps"] if "tools/android/release.sh" in s.get("run", "")]
    for name in KEY:
        assert build["env"][name] == f"${{{{ secrets.{name} }}}}"
    assert build["env"]["TRANIBOR_PHONE_HOSTS"] == "${{ vars.TRANIBOR_PHONE_HOSTS }}"
    # Only that step sees the key, and no cache another run wrote takes part in a signed build.
    others = [s for s in job["steps"] if s is not build]
    assert "secrets." not in yaml.safe_dump(others)
    (gradle,) = [s for s in job["steps"] if s.get("uses", "").startswith("gradle/actions/setup-gradle@")]
    assert gradle["with"]["cache-disabled"] is True
    assert job["outputs"]["signed"] == "${{ steps.build.outputs.signed }}"


def test_an_unsigned_file_is_never_attached_and_the_job_says_what_is_missing() -> None:
    jobs = _jobs("release.yml")
    publish = jobs["phone-publish"]
    assert set(publish["needs"]) == {"changelog", "phone-app"}
    assert publish["if"] == "needs.phone-app.outputs.signed == 'true'"
    (attach,) = [s for s in publish["steps"] if s.get("uses", "").startswith("softprops/")]
    assert attach["with"]["append_body"] is True
    files = attach["with"]["files"].split()
    assert files == ["dist/*.apk", "dist/tranibor-phone-SHA256SUMS"]  # the Play file is not sent
    said = " ".join(s.get("run", "") for s in jobs["phone-app"]["steps"])
    for name in KEY:
        assert name in said
    assert "::warning::" in said and "docs/app-phone.md" in said
    # A failed or unsigned phone build leaves the rest of the release as it was.
    for name, job in jobs.items():
        needs = job.get("needs", [])
        needs = [needs] if isinstance(needs, str) else needs
        assert name == "phone-publish" or not {"phone-app", "phone-publish"} & set(needs), name


def test_the_page_of_the_docs_says_what_an_administrator_adds() -> None:
    text = (ROOT / "docs" / "app-phone.md").read_text(encoding="utf-8")
    for name in (*KEY, "TRANIBOR_PHONE_HOSTS", "web.phoneCertSha256", "TRANIBOR_PHONE_APK_URL",
                 "TRANIBOR_PHONE_APK_SHA256", "TRANIBOR_PHONE_APK_VERSION"):  # fmt: skip
        assert name in text, name


def test_the_version_of_the_dry_run_is_one_android_takes() -> None:
    """The stand-in for Gradle takes any version code; Android refuses 0, so the script does before it."""
    said = re.search(r"release\.sh --version (\S+)", (ROOT / ".github/workflows/ci.yml").read_text("utf-8"))
    assert said is not None
    assert said[1] != "0.0.0"

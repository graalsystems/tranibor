"""The native binaries in the release and in the CI (S62-07, S89-26b, ADR 0377).

`release-binaries.yml` builds the five targets of the CLI and the four of the runner on runners of their
own OS and architecture and smoke-tests each where no Python is available. The release calls it for what was
not built ahead (`test_release_binaries_ahead.py`), signs every file, attaches them to the GitHub release and
puts them in the API image under /opt/tranibor/; `cli-binaries-weekly.yml` calls it on main every week without
a secret; the CI builds the Linux x86_64 one on every pull request that touches what goes into it. These tests
read the workflows and the Dockerfile: a job dropped, a step that no longer runs the smoke test, or an API
image built before its binaries turns them red.
"""

from __future__ import annotations

import importlib.util
import pathlib
import re
import sys
from types import ModuleType

import yaml
from tranibor_contracts.wire import FORMER_NAME

ROOT = pathlib.Path(__file__).resolve().parents[2]
RELEASE = ROOT / ".github" / "workflows" / "release.yml"
BINARIES = ROOT / ".github" / "workflows" / "release-binaries.yml"
CI = ROOT / ".github" / "workflows" / "ci.yml"
WEEKLY = ROOT / ".github" / "workflows" / "cli-binaries-weekly.yml"
DOCKERFILE = ROOT / "docker" / "api.Dockerfile"
BLOCKERS = ROOT / "docs" / "plan" / "BLOCKERS.md"
#: The fixed file names, shared with S62-08 (`tools/cli_binary/build.py` holds the same five): named
#: after the publishing identity's prefix since ADR 0226 R5.
NAMES = {
    "tranibor-linux-x86_64",
    "tranibor-linux-arm64",
    "tranibor-macos-arm64",
    "tranibor-macos-x86_64",
    "tranibor-windows-x86_64.exe",
}
SIGNING_SECRETS = (
    "WINDOWS_CERTIFICATE_PFX_BASE64",
    "WINDOWS_CERTIFICATE_PASSWORD",
    "MACOS_CERTIFICATE_P12_BASE64",
    "MACOS_CERTIFICATE_PASSWORD",
    "MACOS_SIGNING_IDENTITY",
    "MACOS_NOTARY_APPLE_ID",
    "MACOS_NOTARY_TEAM_ID",
    "MACOS_NOTARY_PASSWORD",
)


def _jobs(path: pathlib.Path) -> dict:  # type: ignore[type-arg]
    return yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"]


def _runs(job: dict) -> str:  # type: ignore[type-arg]
    return "\n".join(step.get("run", "") for step in job["steps"])


def _tool() -> ModuleType:
    spec = importlib.util.spec_from_file_location("release_binaries", ROOT / "tools" / "release_binaries.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["release_binaries"] = module
    spec.loader.exec_module(module)
    return module


def _matrix(only: str) -> list[dict[str, str]]:
    """The rows `release-binaries.yml` builds: its matrix is what the script prints."""
    tool = _tool()
    return tool.matrix(tool.select(only))  # type: ignore[no-any-return]


def test_only_the_intel_mac_has_an_advisory_start_up_budget() -> None:
    advisory = {entry["name"] for entry in _matrix("all") if "--warm-start-advisory" in entry["smoke"]}
    assert advisory == {"tranibor-macos-x86_64", "tranibor-outpost-macos-x86_64"}


def test_the_release_builds_the_five_targets_on_native_runners() -> None:
    matrix = _matrix("cli")
    runners = {entry["name"]: entry["runner"] for entry in matrix}
    assert set(runners) == NAMES
    assert runners["tranibor-linux-arm64"].endswith("-arm")
    assert not runners["tranibor-linux-x86_64"].endswith("-arm")
    assert runners["tranibor-macos-x86_64"].endswith("-intel")
    assert (
        runners["tranibor-macos-arm64"].startswith("macos-")
        and "intel" not in runners["tranibor-macos-arm64"]
    )
    assert runners["tranibor-windows-x86_64.exe"].startswith("windows-")
    linux = [entry for entry in matrix if entry["name"].startswith("tranibor-linux")]
    assert all(entry["build"] == "--manylinux" for entry in linux)
    assert all(entry["smoke"] == "--container debian:bookworm-slim" for entry in linux)


def test_the_build_runs_the_script_s_matrix_each_row_on_its_own_runner() -> None:
    jobs = _jobs(BINARIES)
    build = jobs["build"]
    assert build["needs"] == "targets" and "if" not in build, "a skipped job would skip the release after it"
    assert build["strategy"] == {
        "fail-fast": False,
        "matrix": {"include": "${{ fromJSON(needs.targets.outputs.include) }}"},
    }
    assert build["runs-on"] == "${{ matrix.runner }}"
    # `tools/release_binaries.py` finds a target's job in a run by this name.
    assert build["name"] == "${{ matrix.title }}"
    assert 'release_binaries.py matrix --only "$ONLY" --tag "$TAG"' in _runs(jobs["targets"])


def test_each_release_binary_is_smoke_tested_with_the_tag_s_version_before_it_is_kept() -> None:
    job = _jobs(BINARIES)["build"]
    assert job["env"]["BINARY"] == "dist/${{ matrix.kind }}/${{ matrix.name }}"
    runs = _runs(job)
    assert 'tools/cli_binary/build.py --target "$TARGET"' in runs
    assert 'tools/cli_binary/smoke.py "$BINARY" --expect-version "$VERSION" $OPTIONS' in runs
    smoke = next(s for s in job["steps"] if "smoke.py" in s.get("run", ""))
    # The version is the commit's, and the script refuses a tag that is not it (`expected_version`).
    assert smoke["env"]["VERSION"] == "${{ needs.targets.outputs.version }}"
    assert smoke["env"]["OPTIONS"] == "${{ matrix.smoke }}"
    # Skipped for the row that builds nothing, and for no other.
    assert smoke["if"] == "matrix.kind != 'none'" and "continue-on-error" not in smoke
    upload = next(s for s in job["steps"] if s.get("uses", "").startswith("actions/upload-artifact"))
    assert job["steps"].index(smoke) == len(job["steps"]) - 2 and job["steps"][-1] is upload
    assert upload["with"]["name"] == "${{ matrix.kind }}-${{ matrix.name }}"
    assert upload["with"]["if-no-files-found"] == "error"
    called = _jobs(RELEASE)["release-binaries"]
    assert called["uses"] == "./.github/workflows/release-binaries.yml"
    assert called["with"]["tag"] == "${{ github.ref_name }}"


def test_signing_runs_only_when_its_secrets_exist_and_they_are_documented() -> None:
    job = _jobs(BINARIES)["build"]
    text = BINARIES.read_text(encoding="utf-8")
    passed = _jobs(RELEASE)["release-binaries"]["secrets"]
    declared = _workflow(BINARIES)[True]["workflow_call"]["secrets"]
    for secret in SIGNING_SECRETS:
        assert f"secrets.{secret}" in text, secret
        assert passed[secret] == f"${{{{ secrets.{secret} }}}}", (
            "a called workflow has the secrets it is given"
        )
    assert set(passed) == set(declared) == set(SIGNING_SECRETS)
    for key in ("HAS_WINDOWS_CERTIFICATE", "HAS_MACOS_CERTIFICATE", "HAS_MACOS_NOTARY"):
        assert re.fullmatch(r"\$\{\{ secrets\.\w+ != '' \}\}", job["env"][key]), key
    signing = [s for s in job["steps"] if "env.HAS_" in s.get("if", "")]
    assert len(signing) == 3 and all("matrix.kind == 'cli'" in s["if"] for s in signing)
    assert any("signtool" in s["run"] for s in signing) and any("notarytool" in s["run"] for s in signing)
    blockers = BLOCKERS.read_text(encoding="utf-8")
    missing = [secret for secret in SIGNING_SECRETS if secret not in blockers]
    assert not missing, f"BLOCKERS.md does not name {missing}"


def test_the_release_signs_every_file_and_writes_the_manifest() -> None:
    job = _jobs(RELEASE)["cli-release"]
    assert job["needs"] == ["prebuilt-binaries", "release-binaries"]
    assert job["permissions"]["id-token"] == "write"
    runs = _runs(job)
    assert 'tools/cli_binary/release.py dist/cli --version "${GITHUB_REF_NAME#v}"' in runs
    assert "--partial" not in runs
    assert "for file in tranibor-* SHA256SUMS manifest.json; do" in runs
    assert 'cosign sign-blob --yes --bundle "$file.sigstore.json" "$file"' in runs
    assert "cosign verify-blob" in runs


def test_the_api_image_waits_for_the_binaries_and_carries_them() -> None:
    jobs = _jobs(RELEASE)
    assert jobs["api-image"]["needs"] == ["cli-release", "outpost-release"]
    build_step = next(s for s in jobs["api-image"]["steps"] if s.get("id") == "build")
    contexts = build_step["with"]["build-contexts"].splitlines()
    # build-push-action splits its list on newlines only: a comma would name one context `cli` at the path
    # `dist/cli,outpost=dist/outpost`, which is how the 0.31.0 release's API image failed.
    assert contexts == [
        "${{ matrix.image == 'api' && 'cli=dist/cli' || '' }}",
        "${{ matrix.image == 'api' && 'outpost=dist/outpost' || '' }}",
    ]
    assert all("," not in line.split("&&")[1] for line in contexts)
    download = next(
        s for s in jobs["api-image"]["steps"] if s.get("uses", "").startswith("actions/download-artifact")
    )
    assert download["with"]["name"] == "cli-dist" and download["if"] == "matrix.image == 'api'"
    # SHA256SUMS names each file once since 0.34.0 (ADR 0226 R5): every line is checked in the image.
    assert "sha256sum -c SHA256SUMS" in _runs(jobs["api-image"])
    assert "./tranibor-linux-$(uname -m | sed s/aarch64/arm64/) --version" in _runs(jobs["api-image"])


OUTPOST_NAMES = {
    "tranibor-outpost-linux-x86_64",
    "tranibor-outpost-linux-arm64",
    "tranibor-outpost-macos-arm64",
    "tranibor-outpost-macos-x86_64",
}


def test_the_release_builds_the_runner_s_four_files_and_never_a_windows_one() -> None:
    """S89-26b: `tranibor local up` fetches `tranibor-outpost` from the instance, so the release builds,
    smoke-tests
        and publishes it: Linux and macOS (ADR 0262 section 10), on native runners, with the tag's version."""
    jobs = _jobs(RELEASE)
    matrix = _matrix("outpost")
    assert {entry["name"] for entry in matrix} == OUTPOST_NAMES
    assert not any("windows" in entry["name"] for entry in matrix)
    assert {entry["kind"] for entry in matrix} == {"outpost"}, (
        "`build.py --target outpost`, into dist/outpost"
    )
    release = jobs["outpost-release"]
    assert release["needs"] == ["prebuilt-binaries", "release-binaries"]
    assert 'release.py dist/outpost --kind outpost --version "${GITHUB_REF_NAME#v}"' in _runs(release)
    assert "cosign sign-blob" in _runs(release)


def test_the_api_image_carries_the_runner_and_the_release_attaches_it() -> None:
    jobs = _jobs(RELEASE)
    downloads = [
        s["with"]["name"]
        for s in jobs["api-image"]["steps"]
        if s.get("uses", "").startswith("actions/download-artifact")
        and s.get("if") == "matrix.image == 'api'"
    ]
    assert downloads == ["cli-dist", "outpost-dist"]
    check = _runs(jobs["api-image"])
    assert 'grep "  tranibor-outpost-" SHA256SUMS | sha256sum -c -' in check
    assert "./tranibor-outpost-linux-$(uname -m | sed s/aarch64/arm64/) --version" in check
    text = DOCKERFILE.read_text(encoding="utf-8")
    assert re.search(r"^FROM scratch AS outpost$", text, re.M)
    api = text[text.index("FROM commun AS api") : text.index("FROM commun AS worker-local")]
    assert "RUN --mount=type=bind,from=outpost,target=/mnt/outpost" in api
    assert "cp /mnt/outpost/* /opt/tranibor/outpost/" in api
    changelog = jobs["changelog"]
    assert "outpost-release" in changelog["needs"]
    publish = next(
        s for s in changelog["steps"] if s.get("uses", "").startswith("softprops/action-gh-release")
    )
    assert "dist/outpost/*" in publish["with"]["files"].split()
    steps = changelog["steps"]
    outpost_download = next(
        i
        for i, s in enumerate(steps)
        if s.get("uses", "").startswith("actions/download-artifact")
        and s["with"].get("name") == "outpost-dist"
        and s["with"].get("path") == "dist/outpost"
    )
    assert outpost_download < steps.index(publish)


def test_the_github_release_attaches_the_binaries() -> None:
    job = _jobs(RELEASE)["changelog"]
    assert "cli-release" in job["needs"]
    publish = next(s for s in job["steps"] if s.get("uses", "").startswith("softprops/action-gh-release"))
    assert "dist/cli/*" in publish["with"]["files"].split()


def test_the_github_release_no_longer_attaches_the_former_names() -> None:
    """ADR 0226 R5, closed in 0.34.0: the release attaches each binary under `tranibor-<platform>` alone."""
    steps = _jobs(RELEASE)["changelog"]["steps"]
    assert not any("former" in str(step.get("name", "")) for step in steps)
    assert not any("--former-names" in str(step.get("run", "")) for step in steps)


def test_the_api_dockerfile_copies_the_binaries_only_when_given() -> None:
    text = DOCKERFILE.read_text(encoding="utf-8")
    assert re.search(r"^FROM scratch AS cli$", text, re.M)
    api = text[text.index("FROM commun AS api") : text.index("FROM commun AS worker-local")]
    assert "RUN --mount=type=bind,from=cli,target=/mnt/cli" in api
    assert "if [ -f /mnt/cli/manifest.json ]; then" in api
    assert "cp /mnt/cli/* /opt/tranibor/cli/" in api
    # The link under the former directory, kept for the window of ADR 0226 (R9b), is gone since 0.34.0.
    assert "/opt/choregos/cli" not in api
    assert api.rstrip().count("USER 1000") >= 1


def test_the_release_checks_the_api_image_for_no_former_directory() -> None:
    """The release's own check of the API image ran on the tag only, and asked for the link #2546 removed:
    v0.34.0's API images failed it and nothing after them was published. It reads no former directory."""
    steps = _jobs(RELEASE)["api-image"]["steps"]
    check = next(
        step for step in steps if step.get("name") == "the API image carries the CLI binaries, intact"
    )
    assert f"/opt/{FORMER_NAME}" not in check["run"]
    assert "sha256sum -c SHA256SUMS" in check["run"]


def test_the_ci_builds_and_smoke_tests_the_linux_binary_on_pull_requests() -> None:
    jobs = _jobs(CI)
    job = jobs["cli-binary"]
    assert job["if"] == "needs.changes.outputs.cli-binary == 'true' || needs.changes.outputs.full == 'true'"
    runs = _runs(job)
    assert "python3 tools/cli_binary/build.py --manylinux" in runs
    assert "tools/cli_binary/smoke.py dist/cli/tranibor-linux-x86_64" in runs
    assert "--container debian:bookworm-slim" in runs
    cache = next(s for s in job["steps"] if s.get("uses", "").startswith("actions/cache"))
    assert cache["with"]["path"] == "build/cli-binary/cache"
    filters = yaml.safe_load(
        next(s for s in jobs["changes"]["steps"] if s.get("id") == "filter")["with"]["filters"]
    )
    paths = set(filters["cli-binary"])
    assert {"packages/cli/**", "packages/outpost/**", "packages/runner/**", "tools/cli_binary/**"} <= paths
    assert {"uv.lock", "pyproject.toml", "packages/*/pyproject.toml"} <= paths, "what decides the closure"
    # About 20 min a run: the libraries' every line sent it on most pull requests; the full run covers them.
    assert not {"packages/core/**", "packages/contracts/**", "packages/adapters/**"} & paths
    assert "cli-binary" in jobs["ci-ok"]["needs"]


def _workflow(path: pathlib.Path) -> dict:  # type: ignore[type-arg]
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def test_the_five_targets_are_built_every_week_on_main_and_on_demand() -> None:
    workflow = _workflow(WEEKLY)
    triggers = workflow[True]  # PyYAML reads the bare key `on` as True.
    assert set(triggers) == {"schedule", "workflow_dispatch"}, "no push or pull_request trigger"
    (cron,) = (entry["cron"] for entry in triggers["schedule"])
    minute, hour, day_of_month, month, day_of_week = cron.split()
    assert minute.isdigit() and hour.isdigit(), cron
    assert (day_of_month, month) == ("*", "*") and day_of_week.isdigit(), f"not weekly: {cron}"
    assert "weekly" in workflow["name"] and "CLI" in workflow["name"]


def test_the_weekly_job_is_the_release_s_build_without_a_secret_and_publishes_nothing() -> None:
    workflow = _workflow(WEEKLY)
    assert workflow["permissions"] == {"contents": "read"}
    # No `secrets:` at all: `inherit` would sign on main, every week.
    assert workflow["jobs"] == {
        "cli-binaries": {
            "name": "weekly",
            "uses": "./.github/workflows/release-binaries.yml",
            "permissions": {"contents": "read"},
            "with": {"only": "cli"},
        }
    }
    assert {entry["name"] for entry in _matrix("cli")} == NAMES


def test_the_shared_build_reads_only_and_neither_signs_with_cosign_nor_publishes() -> None:
    workflow = _workflow(BINARIES)
    assert workflow["permissions"] == {"contents": "read"}
    assert not [name for name, job in workflow["jobs"].items() if "permissions" in job]
    # What runs, without the comments that say what is left out.
    text = yaml.safe_dump(workflow)
    for marker in ("cosign", "id-token", "action-gh-release", "docker/login-action", "release.py"):
        assert marker not in text, marker

"""The native CLI binaries in the release and in the CI (S62-07).

The release builds the five targets on runners of their own OS and architecture, smoke-tests each
where no Python is available, signs every file, attaches them to the GitHub release and puts them in
the API image under /opt/tranibor/cli/; the CI builds the Linux x86_64 one on every pull request that
touches what goes into it, and `cli-binaries-weekly.yml` builds the five on main every week with the
release's steps minus the signatures. These tests read the workflows and the Dockerfile: a job dropped, a step
that no longer runs the smoke test, or an image built before its binaries turns them red.
"""

from __future__ import annotations

import pathlib
import re

import yaml
from tranibor_contracts.wire import FORMER_NAME

ROOT = pathlib.Path(__file__).resolve().parents[2]
RELEASE = ROOT / ".github" / "workflows" / "release.yml"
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


def test_only_the_intel_mac_has_an_advisory_start_up_budget() -> None:
    for workflow in (RELEASE, WEEKLY):
        (matrix,) = [
            job["strategy"]["matrix"]["include"]
            for job in _jobs(workflow).values()
            if {entry.get("name") for entry in job.get("strategy", {}).get("matrix", {}).get("include", [])}
            == NAMES
        ]
        advisory = {entry["name"] for entry in matrix if "--warm-start-advisory" in entry["smoke"]}
        assert advisory == {"tranibor-macos-x86_64"}, workflow.name
    outposts = [
        entry
        for job in _jobs(RELEASE).values()
        for entry in job.get("strategy", {}).get("matrix", {}).get("include", [])
        if str(entry.get("name")).startswith("tranibor-outpost-") and "smoke" in entry
    ]
    assert len(outposts) == 4
    assert {entry["name"] for entry in outposts if "--warm-start-advisory" in entry["smoke"]} == {
        "tranibor-outpost-macos-x86_64"
    }


def test_the_release_builds_the_five_targets_on_native_runners() -> None:
    matrix = _jobs(RELEASE)["cli-binaries"]["strategy"]["matrix"]["include"]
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


def test_each_release_binary_is_smoke_tested_with_the_tag_s_version() -> None:
    job = _jobs(RELEASE)["cli-binaries"]
    runs = _runs(job)
    assert "tools/cli_binary/build.py" in runs
    assert 'tools/cli_binary/smoke.py "dist/cli/${{ matrix.name }}"' in runs
    assert '--expect-version "${GITHUB_REF_NAME#v}" ${{ matrix.smoke }}' in runs
    smoke = next(s for s in job["steps"] if "smoke.py" in s.get("run", ""))
    assert "if" not in smoke and "continue-on-error" not in smoke
    names = [step.get("name", step.get("uses", "")) for step in job["steps"]]
    assert names.index("smoke test, where no Python is available") > names.index("build")


def test_signing_runs_only_when_its_secrets_exist_and_they_are_documented() -> None:
    job = _jobs(RELEASE)["cli-binaries"]
    text = RELEASE.read_text(encoding="utf-8")
    for secret in SIGNING_SECRETS:
        assert f"secrets.{secret}" in text, secret
    for key in ("HAS_WINDOWS_CERTIFICATE", "HAS_MACOS_CERTIFICATE", "HAS_MACOS_NOTARY"):
        assert re.fullmatch(r"\$\{\{ secrets\.\w+ != '' \}\}", job["env"][key]), key
    conditional = {s["name"]: s["if"] for s in job["steps"] if "if" in s and "env.HAS_" in s["if"]}
    assert any("signtool" in s.get("run", "") for s in job["steps"] if s.get("name") in conditional)
    assert any("notarytool" in s.get("run", "") for s in job["steps"] if s.get("name") in conditional)
    blockers = BLOCKERS.read_text(encoding="utf-8")
    missing = [secret for secret in SIGNING_SECRETS if secret not in blockers]
    assert not missing, f"BLOCKERS.md does not name {missing}"


def test_the_release_signs_every_file_and_writes_the_manifest() -> None:
    job = _jobs(RELEASE)["cli-release"]
    assert job["needs"] == "cli-binaries"
    assert job["permissions"]["id-token"] == "write"
    runs = _runs(job)
    assert 'tools/cli_binary/release.py dist/cli --version "${GITHUB_REF_NAME#v}"' in runs
    assert "--partial" not in runs
    assert "for file in tranibor-* SHA256SUMS manifest.json; do" in runs
    assert 'cosign sign-blob --yes --bundle "$file.sigstore.json" "$file"' in runs
    assert "cosign verify-blob" in runs


def test_the_images_wait_for_the_binaries_and_the_api_image_carries_them() -> None:
    jobs = _jobs(RELEASE)
    assert jobs["images"]["needs"] == ["cli-release", "outpost-release"]
    build_step = next(s for s in jobs["images"]["steps"] if s.get("id") == "build")
    contexts = build_step["with"]["build-contexts"].splitlines()
    # build-push-action splits its list on newlines only: a comma would name one context `cli` at the path
    # `dist/cli,outpost=dist/outpost`, which is how the 0.31.0 release's API image failed.
    assert contexts == [
        "${{ matrix.image == 'api' && 'cli=dist/cli' || '' }}",
        "${{ matrix.image == 'api' && 'outpost=dist/outpost' || '' }}",
    ]
    assert all("," not in line.split("&&")[1] for line in contexts)
    download = next(
        s for s in jobs["images"]["steps"] if s.get("uses", "").startswith("actions/download-artifact")
    )
    assert download["with"]["name"] == "cli-dist" and download["if"] == "matrix.image == 'api'"
    # SHA256SUMS names each file once since 0.34.0 (ADR 0226 R5): every line is checked in the image.
    assert "sha256sum -c SHA256SUMS" in _runs(jobs["images"])
    assert "./tranibor-linux-$(uname -m | sed s/aarch64/arm64/) --version" in _runs(jobs["images"])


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
    matrix = jobs["outpost-binaries"]["strategy"]["matrix"]["include"]
    assert {entry["name"] for entry in matrix} == OUTPOST_NAMES
    assert not any("windows" in entry["name"] for entry in matrix)
    runs = _runs(jobs["outpost-binaries"])
    assert "build.py --target outpost" in runs
    assert 'tools/cli_binary/smoke.py "dist/outpost/${{ matrix.name }}"' in runs
    assert '--expect-version "${GITHUB_REF_NAME#v}"' in runs
    release = jobs["outpost-release"]
    assert release["needs"] == "outpost-binaries"
    assert 'release.py dist/outpost --kind outpost --version "${GITHUB_REF_NAME#v}"' in _runs(release)
    assert "cosign sign-blob" in _runs(release)


def test_the_api_image_carries_the_runner_and_the_release_attaches_it() -> None:
    jobs = _jobs(RELEASE)
    downloads = [
        s["with"]["name"]
        for s in jobs["images"]["steps"]
        if s.get("uses", "").startswith("actions/download-artifact")
        and s.get("if") == "matrix.image == 'api'"
    ]
    assert downloads == ["cli-dist", "outpost-dist"]
    check = _runs(jobs["images"])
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
    steps = _jobs(RELEASE)["images"]["steps"]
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


def _release_steps_without_signing() -> list[dict]:  # type: ignore[type-arg]
    steps = _jobs(RELEASE)["cli-binaries"]["steps"]
    return [step for step in steps if "env.HAS_" not in step.get("if", "")]


def test_the_five_targets_are_built_every_week_on_main_and_on_demand() -> None:
    workflow = _workflow(WEEKLY)
    triggers = workflow[True]  # PyYAML reads the bare key `on` as True.
    assert set(triggers) == {"schedule", "workflow_dispatch"}, "no push or pull_request trigger"
    (cron,) = (entry["cron"] for entry in triggers["schedule"])
    minute, hour, day_of_month, month, day_of_week = cron.split()
    assert minute.isdigit() and hour.isdigit(), cron
    assert (day_of_month, month) == ("*", "*") and day_of_week.isdigit(), f"not weekly: {cron}"
    assert "weekly" in workflow["name"] and "CLI" in workflow["name"]


def test_the_weekly_job_has_the_release_s_matrix_runners_and_cache() -> None:
    release = _jobs(RELEASE)["cli-binaries"]
    weekly = _jobs(WEEKLY)["cli-binaries"]
    assert weekly["strategy"] == release["strategy"]
    assert {entry["name"] for entry in weekly["strategy"]["matrix"]["include"]} == NAMES
    assert weekly["runs-on"] == release["runs-on"] == "${{ matrix.runner }}"
    assert weekly["name"] == release["name"]
    assert weekly["defaults"] == release["defaults"]
    release_env = {k: v for k, v in release["env"].items() if not k.startswith("HAS_")}
    assert weekly["env"] == release_env
    assert weekly["env"]["NUITKA_CACHE_DIR"] == "${{ github.workspace }}/build/cli-binary/cache/nuitka"


def test_the_weekly_job_runs_the_release_s_steps_minus_the_signatures() -> None:
    release = _release_steps_without_signing()
    weekly = _jobs(WEEKLY)["cli-binaries"]["steps"]
    assert len(release) == len(_jobs(RELEASE)["cli-binaries"]["steps"]) - 3, "three signing steps"
    assert [s.get("name", s.get("uses")) for s in weekly] == [s.get("name", s.get("uses")) for s in release]
    for ours, theirs in zip(weekly, release, strict=True):
        if ours.get("name") == "smoke test, where no Python is available":
            # The one difference: no tag on main, so the version is the CLI package's.
            assert ours["env"] == theirs["env"]
            assert "if" not in ours and "continue-on-error" not in ours
            assert (
                theirs["run"].replace(
                    '--expect-version "${GITHUB_REF_NAME#v}"', '--expect-version "$version"'
                )
                in ours["run"]
            )
            assert ours["run"].startswith(
                """version="$(sed -n 's/^version = "\\(.*\\)"$/\\1/p' packages/cli/pyproject.toml)"\n"""
            )
        else:
            assert ours == theirs, ours.get("name", ours.get("uses"))


def test_the_weekly_workflow_reads_only_and_neither_signs_nor_publishes() -> None:
    workflow = _workflow(WEEKLY)
    assert workflow["permissions"] == {"contents": "read"}
    for name, job in workflow["jobs"].items():
        assert job.get("permissions", {"contents": "read"}) == {"contents": "read"}, name
    # What runs, without the comments that say what is left out.
    text = yaml.safe_dump(workflow)
    assert "secrets." not in text and "secrets:" not in text
    for marker in (
        "cosign",
        "id-token",
        "signtool",
        "codesign",
        "notarytool",
        "keychain",
        "action-gh-release",
        "docker/login-action",
        "release.py",
    ):
        assert marker not in text, marker
    assert set(workflow["jobs"]) == {"cli-binaries"}

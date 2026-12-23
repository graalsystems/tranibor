"""The desktop release in `release.yml` (S89-50, ADR 0243 section 9).

No signing secret exists where these tests run, so they read the workflow and the app's configuration: each
secret the signing needs is named, the refusal of an unsigned build runs BEFORE anything is built, the
updater's manifest is signed with its own key before it is published, and a desktop failure cannot hold back
the rest of the release. `tests/tools/test_desktop_release.py` holds what the refusal and the manifest do.
"""

from __future__ import annotations

import importlib.util
import json
import os
import pathlib
import re
import subprocess

import yaml
from tranibor_core.publishing import PUBLISHING

ROOT = pathlib.Path(__file__).resolve().parents[2]
RELEASE = ROOT / ".github" / "workflows" / "release.yml"
CONFIG = ROOT / "apps" / "desktop" / "src-tauri" / "tauri.conf.json"
SECRETS = (
    "MACOS_CERTIFICATE_P12_BASE64",
    "MACOS_CERTIFICATE_PASSWORD",
    "MACOS_SIGNING_IDENTITY",
    "MACOS_NOTARY_APPLE_ID",
    "MACOS_NOTARY_TEAM_ID",
    "MACOS_NOTARY_PASSWORD",
    "WINDOWS_CERTIFICATE_PFX_BASE64",
    "WINDOWS_CERTIFICATE_PASSWORD",
    "TAURI_SIGNING_PRIVATE_KEY",
    "TAURI_SIGNING_PRIVATE_KEY_PASSWORD",
)


def _jobs() -> dict:  # type: ignore[type-arg]
    return yaml.safe_load(RELEASE.read_text(encoding="utf-8"))["jobs"]


def _steps(job: str) -> list[dict]:  # type: ignore[type-arg]
    return _jobs()[job]["steps"]


def _index(job: str, needle: str) -> int:
    for position, step in enumerate(_steps(job)):
        if needle in step.get("run", "") or needle in step.get("name", ""):
            return position
    raise AssertionError(f"{job} has no step with {needle!r}")


def test_the_release_names_every_secret_the_signing_needs() -> None:
    text = json.dumps(_jobs()["desktop-binaries"]) + json.dumps(_jobs()["desktop-release"])
    for secret in SECRETS:
        assert f"secrets.{secret}" in text, secret
    assert "vars.DESKTOP_UPDATER_PUBKEY" in text, "the public half is a variable, not a secret"
    # Only names: a value written into the workflow would be one in the repository.
    assert not re.search(r"-----BEGIN|dW50cnVzdGVkIGNvbW1lbnQ", RELEASE.read_text(encoding="utf-8"))


def test_the_four_installers_are_built_on_runners_of_their_own_system() -> None:
    matrix = _jobs()["desktop-binaries"]["strategy"]["matrix"]["include"]
    runners = {entry["platform"]: entry["runner"] for entry in matrix}
    assert set(runners) == {"macos-arm64", "macos-x86_64", "windows-x86_64", "linux-x86_64"}
    assert runners["macos-x86_64"].endswith("-intel") and runners["windows-x86_64"].startswith("windows")
    bundles = {entry["platform"]: entry["bundles"] for entry in matrix}
    assert bundles["macos-arm64"] == "dmg,app" and bundles["windows-x86_64"] == "nsis"
    assert bundles["linux-x86_64"] == "appimage,deb"
    assert _jobs()["desktop-binaries"]["needs"] == ["cli-release", "outpost-release"], (
        "the app ships the release's own binaries"
    )


def test_an_unsigned_build_is_refused_before_anything_is_built() -> None:
    preflight = _index("desktop-binaries", "desktop_release.py preflight")
    assert preflight < _index("desktop-binaries", "sidecars")
    assert preflight < _index("desktop-binaries", "tauri build")
    step = _steps("desktop-binaries")[preflight]
    assert "if" not in step, "no condition can skip the refusal"
    script = step["run"]
    assert "--allow-unsigned" in script and "DESKTOP_ALLOW_UNSIGNED" in script
    assert step["env"]["DESKTOP_ALLOW_UNSIGNED"] == "${{ vars.DESKTOP_ALLOW_UNSIGNED }}"
    # The waiver is the one place --allow-unsigned appears, and only behind the variable.
    assert RELEASE.read_text(encoding="utf-8").count("--allow-unsigned") == 1
    for secret in SECRETS[:8]:
        assert secret in step["env"], f"the refusal reads {secret}"


def test_the_updaters_manifest_is_signed_with_its_own_key_before_it_is_published() -> None:
    manifest = _index("desktop-release", "desktop_release.py manifest")
    signing = _index("desktop-release", "signer sign")
    cosign = _index("desktop-release", "cosign sign-blob")
    assert manifest < signing < cosign
    sign = _steps("desktop-release")[signing]
    assert sign["env"]["TAURI_SIGNING_PRIVATE_KEY"] == "${{ secrets.TAURI_SIGNING_PRIVATE_KEY }}"
    assert "latest.json" in sign["run"]
    assert _jobs()["desktop-release"]["needs"] == "desktop-binaries"
    # Every file is also checksummed and signed keyless, as the CLI's are.
    assert (
        "SHA256SUMS" in _steps("desktop-release")[cosign]["run"]
        or _index("desktop-release", "SHA256SUMS") < cosign
    )


def test_a_desktop_failure_holds_back_nothing_else_and_nothing_publishes_without_the_release() -> None:
    jobs = _jobs()
    for name in ("desktop-binaries", "desktop-release", "desktop-publish"):
        assert name not in jobs["changelog"]["needs"], (
            "an unsigned desktop build must not stop the CLI's release"
        )
        assert all(name not in (jobs[other].get("needs") or []) for other in ("images", "manifest", "chart"))
    needs = jobs["desktop-publish"]["needs"]
    assert set(needs) == {"changelog", "desktop-release"}
    assert jobs["desktop-publish"]["permissions"]["contents"] == "write"
    publish = "\n".join(str(step) for step in _steps("desktop-publish"))
    assert "dist/desktop/*" in publish
    assert "body" not in "".join(str(s.get("with", {}).keys()) for s in _steps("desktop-publish")), (
        "the notes the changelog job wrote are not replaced"
    )


def test_an_unsigned_publication_says_so_in_the_release_notes() -> None:
    publish = "\n".join(step.get("run", "") for step in _steps("desktop-publish"))
    assert "gh release edit" in publish and "UNSIGNED" in publish


def test_the_app_is_configured_to_make_and_check_updater_artifacts() -> None:
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    bundle = config["bundle"]
    assert bundle["createUpdaterArtifacts"] is True
    assert set(bundle["targets"]) == {"dmg", "app", "nsis", "appimage", "deb"}
    updater = config["plugins"]["updater"]
    (endpoint,) = updater["endpoints"]
    assert endpoint.startswith(f"{PUBLISHING.source_repository}/releases/latest/download/")
    assert endpoint.endswith("/latest.json")
    assert updater["pubkey"] == "", (
        "the key comes from the release (DESKTOP_UPDATER_PUBKEY), never from the tree"
    )
    assert bundle["macOS"]["hardenedRuntime"] is True
    assert bundle["windows"]["nsis"]["installMode"] == "currentUser"
    assert bundle["externalBin"] == ["binaries/tranibor", "binaries/tranibor-outpost"]


def _config_step() -> dict:  # type: ignore[type-arg]
    return _steps("desktop-binaries")[_index("desktop-binaries", "desktop_release.py config")]


def test_the_windows_signing_command_is_asked_for_only_on_windows_and_only_with_a_certificate() -> None:
    """Runs the workflow's own line: `--sign-windows` reaches the build config on Windows with a certificate,
    and in no other case (without it, `signCommand` would fail every build or sign with nothing)."""
    step = _config_step()
    assert step["env"]["WINDOWS_CERTIFICATE_PFX_BASE64"] == "${{ secrets.WINDOWS_CERTIFICATE_PFX_BASE64 }}"
    (line,) = [ln.strip() for ln in step["run"].splitlines() if "--sign-windows" in ln]
    for runner_os, certificate, expected in (
        ("Windows", "pfx", ["--sign-windows"]),
        ("Windows", "", []),
        ("Linux", "pfx", []),
        ("macOS", "pfx", []),
    ):
        script = f'args=()\n{line.replace("${{ runner.os }}", runner_os)}\necho "${{args[@]}}"\n'
        done = subprocess.run(
            ["bash", "-c", script],
            env={"PATH": os.environ["PATH"], "WINDOWS_CERTIFICATE_PFX_BASE64": certificate},
            capture_output=True,
            text=True,
            check=True,
        )
        assert done.stdout.split() == expected, (runner_os, certificate)


def test_the_manifest_is_made_for_the_repository_that_runs_the_release() -> None:
    """`desktop_release.py manifest` has no default address (the publishing identity is not spelled in the
    tool): the workflow must pass the repository it runs in."""
    step = _steps("desktop-release")[_index("desktop-release", "desktop_release.py manifest")]
    assert '--repository "${{ github.server_url }}/${{ github.repository }}"' in step["run"]


def test_the_notes_say_what_an_unsigned_installer_costs_without_naming_the_missing_secrets(
    tmp_path: pathlib.Path,
) -> None:
    # `tools/` is not a package on the path in every job (`core-without-plugins` runs this file alone):
    # the module is loaded from its file.
    spec = importlib.util.spec_from_file_location("desktop_release", ROOT / "tools" / "desktop_release.py")
    assert spec is not None and spec.loader is not None
    dr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(dr)

    env = dict.fromkeys(dr.UPDATER_SECRETS, "set")
    warnings = tmp_path / "dist" / "desktop-warnings"
    warnings.mkdir(parents=True)
    for platform in ("macos-arm64", "windows-x86_64"):
        lines = dr.preflight(platform, env, allow_unsigned=True)
        (warnings / f"{platform}.txt").write_text("".join(f"::warning::{line}\n" for line in lines), "utf-8")
    run = next(step["run"] for step in _steps("desktop-publish") if "gh release edit" in step.get("run", ""))
    block = run[run.index("{") : run.index("} >> notes.md") + len("} >> notes.md")]
    subprocess.run(["bash", "-c", block], cwd=tmp_path, check=True)
    notes = (tmp_path / "notes.md").read_text("utf-8")
    assert "### Desktop app: installers not signed yet" in notes
    for family in ("macos", "windows"):
        assert dr.UNSIGNED_CONSEQUENCE[family] in notes
    for names in dr.SYSTEM_SECRETS.values():
        assert not any(name in notes for name in names), notes
    assert "DESKTOP_ALLOW_UNSIGNED" not in notes
    assert notes.count("\n- ") == 2

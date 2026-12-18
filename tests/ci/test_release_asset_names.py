"""One release holds one asset per name (v0.33.0): the CLI, the runner and the desktop app each write a
`SHA256SUMS`, so what each job attaches never shares a name with another's. The CLI keeps the plain names its
documentation downloads (docs/cli.md); the runner's and the app's take their prefixes before the upload."""

from __future__ import annotations

import pathlib

import yaml

RELEASE = pathlib.Path(__file__).resolve().parents[2] / ".github" / "workflows" / "release.yml"


def _steps(job: str) -> list[dict]:  # type: ignore[type-arg]
    return yaml.safe_load(RELEASE.read_text(encoding="utf-8"))["jobs"][job]["steps"]


def _before_upload(job: str, needle: str) -> dict:  # type: ignore[type-arg]
    steps = _steps(job)
    upload = next(i for i, s in enumerate(steps) if "action-gh-release" in str(s.get("uses", "")))
    renames = [i for i, s in enumerate(steps) if needle in s.get("run", "")]
    assert renames and renames[0] < upload, f"{job}: the rename comes before the upload"
    return steps[renames[0]]


def test_the_runner_s_sums_and_manifest_are_renamed_before_the_release_is_written() -> None:
    step = _before_upload("changelog", 'mv "$file" "tranibor-outpost-$file"')
    assert step["working-directory"] == "dist/outpost"
    for name in ("SHA256SUMS", "SHA256SUMS.sigstore.json", "manifest.json", "manifest.json.sigstore.json"):
        assert name in step["run"]


def test_the_app_s_sums_are_renamed_before_they_join_the_release() -> None:
    step = _before_upload("desktop-publish", 'mv "$file" "Tranibor-desktop-$file"')
    assert step["working-directory"] == "dist/desktop"
    assert "SHA256SUMS SHA256SUMS.sigstore.json" in step["run"]


def test_the_cli_keeps_the_names_its_documentation_downloads() -> None:
    cli = pathlib.Path(__file__).resolve().parents[2] / "docs" / "cli.md"
    assert "releases/download/v<version>/SHA256SUMS" in cli.read_text(encoding="utf-8")
    assert not any("dist/cli" in s.get("working-directory", "") for s in _steps("changelog"))

"""The manifest job assembles each image from its own architectures' digests, and nothing else.

Release 0.33.5 failed at `manifest and signature` for `api`, `web` and `orchestrator`: the job downloaded
`digest-<image>-*`, which also takes `digest-api-local-*` once the `-local` images joined the build matrix
(#3219), and `docker buildx imagetools create` then looked for `tranibor-api-local`'s digests in
`tranibor-api`: `not found`. The job now downloads each architecture's artifact by its exact name.
The API's image has a build and a manifest job of its own since ADR 0377, with the same steps.
"""

from __future__ import annotations

import fnmatch
import pathlib
from typing import Any

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]


def _jobs() -> dict[str, Any]:
    loaded = yaml.safe_load((ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8"))
    return dict(loaded["jobs"])


def _build_matrix() -> dict[str, Any]:
    """The images of the two build jobs together, on the platforms they share."""
    jobs = _jobs()
    others, api = (jobs[name]["strategy"]["matrix"] for name in ("images", "api-image"))
    assert others["platform"] == api["platform"] and api["image"] == ["api"]
    return {"image": [*api["image"], *others["image"]], "platform": others["platform"]}


def _uploaded(image: str, platform: str) -> str:
    return f"digest-{image}-{platform}"


def _downloads() -> list[dict[str, Any]]:
    jobs = _jobs()
    steps = jobs["manifest"]["steps"]
    assert jobs["api-manifest"]["steps"] == steps
    return [
        dict(step.get("with") or {}) for step in steps if "download-artifact" in str(step.get("uses", ""))
    ]


def _taken(image: str, uploads: list[str]) -> set[str]:
    """The artifacts the manifest job of `image` downloads, among `uploads`."""
    taken: set[str] = set()
    for download in _downloads():
        if "name" in download:
            name = download["name"].replace("${{ matrix.image }}", image)
            taken |= {upload for upload in uploads if upload == name}
        if "pattern" in download:
            pattern = download["pattern"].replace("${{ matrix.image }}", image)
            taken |= {upload for upload in uploads if fnmatch.fnmatchcase(upload, pattern)}
    return taken


def test_each_image_is_assembled_from_its_own_architectures_only() -> None:
    matrix = _build_matrix()
    uploads = [_uploaded(image, platform) for image in matrix["image"] for platform in matrix["platform"]]
    for image in matrix["image"]:
        expected = {_uploaded(image, platform) for platform in matrix["platform"]}
        assert _taken(image, uploads) == expected, image


def test_the_former_pattern_would_have_mixed_the_local_images_in() -> None:
    """The check above reads the workflow as GitHub does: the pattern of 0.33.5 fails it."""
    matrix = _build_matrix()
    uploads = [_uploaded(image, platform) for image in matrix["image"] for platform in matrix["platform"]]
    mixed = {u for u in uploads if fnmatch.fnmatchcase(u, "digest-api-*")}
    assert "digest-api-local-amd64" in mixed, "an image name is the prefix of another's"


def test_the_manifest_job_downloads_one_artifact_per_architecture() -> None:
    matrix = _build_matrix()
    names = sorted(download["name"] for download in _downloads())
    assert names == sorted(f"digest-${{{{ matrix.image }}}}-{platform}" for platform in matrix["platform"])
    assert all("pattern" not in download for download in _downloads())

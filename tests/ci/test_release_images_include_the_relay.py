"""The relay image is built, signed and admitted like its neighbours (S89-43, ADR 0244).

`test_publishing_identity.py::test_the_tree_follows_the_definition` goes red for other reasons on some trees,
which hides a lost matrix entry; these checks read each place on their own: `IMAGE_COMPONENTS`, both matrices
of the release workflow (and the Dockerfile the build matrix names) and the admission policy's image globs.
"""

from __future__ import annotations

import pathlib
from typing import Any

import yaml
from tranibor_core.publishing import IMAGE_COMPONENTS, LOCAL_IMAGE_COMPONENTS, PUBLISHING

ROOT = pathlib.Path(__file__).resolve().parents[2]


def _release_jobs() -> dict[str, Any]:
    loaded = yaml.safe_load((ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8"))
    return dict(loaded["jobs"])


def _matrices() -> list[dict[str, Any]]:
    found = [
        dict(job["strategy"]["matrix"])
        for job in _release_jobs().values()
        if "image" in (job.get("strategy") or {}).get("matrix", {})
    ]
    assert len(found) >= 2, "the build matrix and the signing matrix"
    return found


def test_relay_is_an_image_component() -> None:
    assert "relay" in IMAGE_COMPONENTS


def test_the_release_builds_and_signs_every_component_once() -> None:
    """The API's image has jobs of its own (ADR 0377): with the others', they make the whole list."""
    for building in (True, False):
        images = [i for m in _matrices() if ("include" in m) is building for i in m["image"]]
        assert sorted(images) == sorted([*IMAGE_COMPONENTS, *LOCAL_IMAGE_COMPONENTS]), images


def test_the_build_matrix_names_the_relay_s_dockerfile() -> None:
    (build,) = [m for m in _matrices() if "include" in m and "relay" in m["image"]]
    (relay,) = [i for i in build["include"] if i["image"] == "relay"]
    assert relay["file"] == "docker/relay.Dockerfile"
    assert (ROOT / relay["file"]).is_file()


def test_the_admission_policy_names_the_relay_image() -> None:
    text = (ROOT / "infra" / "policies" / "images.yaml").read_text(encoding="utf-8")
    for component in IMAGE_COMPONENTS:
        assert f'"{PUBLISHING.image_name(component)}*"' in text, component

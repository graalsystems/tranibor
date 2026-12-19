"""`docker compose up` pulls the release's images instead of building them (#3219).

Each platform service of `compose.yaml` names an image the release publishes, and the images only the local
install runs (`web-local`, `orchestrator-local`) are built by `release.yml` from the very Dockerfile, target
and arguments `compose.build.yaml` builds from source. What these checks cannot prove, and only a release can:
that the images are pushed, signed, scanned and pullable without an account, and how long a cold `up` takes.
"""

from __future__ import annotations

import pathlib
import re
from typing import Any

import yaml
from tranibor_core.publishing import IMAGE_COMPONENTS, LOCAL_IMAGE_COMPONENTS, PUBLISHING

ROOT = pathlib.Path(__file__).resolve().parents[2]
COMPOSE = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))
BUILD = yaml.safe_load((ROOT / "compose.build.yaml").read_text(encoding="utf-8"))
RELEASE = yaml.safe_load((ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8"))
#: The services that run this repository's own platform code.
PLATFORM = {"migrate", "api", "seed", "worker", "web"}
#: The image each is, as a component of the release.
COMPONENT = {
    "migrate": "api",
    "api": "api",
    "seed": "api",
    "worker": "orchestrator-local",
    "web": "web-local",
}


def _published(image: str) -> str:
    """The release component an image reference names, or fail."""
    prefix = re.escape(PUBLISHING.image(f"{PUBLISHING.image_prefix}-"))
    found = re.fullmatch(rf"{prefix}(?P<c>[a-z-]+):\$\{{TRANIBOR_VERSION:-[^}}]+\}}", image)
    assert found, image
    return found.group("c")


def _build_entries() -> dict[str, dict[str, Any]]:
    job = RELEASE["jobs"]["images"]
    return {str(i["image"]): dict(i) for i in job["strategy"]["matrix"]["include"]}


def test_every_platform_service_pulls_an_image_the_release_publishes() -> None:
    services = COMPOSE["services"]
    assert set(services) >= PLATFORM
    published = {*IMAGE_COMPONENTS, *LOCAL_IMAGE_COMPONENTS}
    for name in sorted(PLATFORM):
        service = services[name]
        assert "build" not in service, f"{name}: a plain `docker compose up` must not build (#3219)"
        component = _published(str(service["image"]))
        assert component == COMPONENT[name], name
        assert component in published, f"{name}: {component} is not an image the release publishes"
    release_matrix = RELEASE["jobs"]["images"]["strategy"]["matrix"]["image"]
    sign_matrix = RELEASE["jobs"]["manifest"]["strategy"]["matrix"]["image"]
    for component in set(COMPONENT.values()):
        assert component in release_matrix and component in sign_matrix, f"{component}: built but not signed"


def test_the_from_source_override_builds_every_service_the_release_builds() -> None:
    for name in sorted(PLATFORM):
        build = BUILD["services"][name]["build"]
        assert (ROOT / build["dockerfile"]).is_file(), name
        assert BUILD["services"][name]["image"].endswith(":local"), name


def test_the_published_local_images_are_built_as_compose_builds_them() -> None:
    entries = _build_entries()
    worker = entries["orchestrator-local"]
    assert (worker["file"], worker["target"]) == ("docker/api.Dockerfile", "worker-local")
    built = BUILD["services"]["worker"]["build"]
    assert (built["dockerfile"], built["target"]) == (worker["file"], worker["target"])

    web = entries["web-local"]
    assert web["file"] == BUILD["services"]["web"]["build"]["dockerfile"] == "docker/web.Dockerfile"
    released = dict(line.split("=", 1) for line in str(web["args"]).split())
    compose = {k: str(v) for k, v in BUILD["services"]["web"]["build"]["args"].items() if v is not None}
    for key in ("TRANIBOR_API_URL", "NEXT_PUBLIC_DEV_LOGIN", "NEXT_PUBLIC_DEV_LOGIN_NEXT"):
        assert released[key] == compose[key], key
    # The compose's value is `${TRANIBOR_ADMIN_EMAIL:-<default>}`: the release bakes that default.
    assert (
        compose["NEXT_PUBLIC_DEV_LOGIN_EMAIL"]
        == f"${{TRANIBOR_ADMIN_EMAIL:-{released['NEXT_PUBLIC_DEV_LOGIN_EMAIL']}}}"
    )


def test_the_production_images_stay_what_they_were() -> None:
    """The decision of #3219: development sign-in is baked into `web-local` ALONE. `web` has no build argument
    and `orchestrator` stays the `worker` target, without the Docker CLI and the socket's root user."""
    entries = _build_entries()
    assert "args" not in entries["web"]
    assert entries["web"]["target"] == ""
    assert entries["orchestrator"]["target"] == "worker"
    assert "args" not in entries["orchestrator"] and "args" not in entries["api"]
    dockerfile = (ROOT / "docker/web.Dockerfile").read_text(encoding="utf-8")
    assert "ARG NEXT_PUBLIC_DEV_LOGIN=false" in dockerfile, "the default build has no development sign-in"
    for key in ("TRANIBOR_DEV_LOGIN_ENABLED", "NEXT_PUBLIC_DEV_LOGIN"):
        for component in ("api", "orchestrator", "web"):
            assert key not in str(entries[component]), (component, key)


def test_the_release_passes_the_local_arguments_to_the_build() -> None:
    steps = RELEASE["jobs"]["images"]["steps"]
    (build,) = [s for s in steps if str(s.get("uses", "")).startswith("docker/build-push-action")]
    assert "${{ matrix.args }}" in build["with"]["build-args"], "web-local's arguments never reach the build"
    assert "REVISION=${{ github.sha }}" in build["with"]["build-args"]


def test_the_from_source_path_is_the_one_the_ci_proves() -> None:
    """The `local-install` job builds and starts the install FROM SOURCE: the release's images cannot hold the
    change under test."""
    job = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))["jobs"][
        "local-install"
    ]
    assert job["env"]["COMPOSE_FILE"] == "compose.yaml:compose.build.yaml"
    filters = next(
        s
        for s in yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))["jobs"][
            "changes"
        ]["steps"]
        if s.get("id") == "filter"
    )
    assert "compose.build.yaml" in yaml.safe_load(filters["with"]["filters"])["local-install"]


def test_the_quick_start_says_how_to_build_instead() -> None:
    for page in ("README.md", "docs/deployment.md"):
        text = (ROOT / page).read_text(encoding="utf-8")
        assert "compose.build.yaml" in text, page

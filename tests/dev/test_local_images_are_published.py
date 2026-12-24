"""`docker compose up` pulls the release's images when they exist, and builds otherwise (#3219).

Each platform service of `compose.yaml` names BOTH an image the release publishes and the `build:` that makes
it from this checkout: Compose (no `pull_policy`) pulls first and builds what the registry lacks, so the quick
start is the same before and after the next release; `up --build` forces the source. The images only the local
install runs (`web-local`, `orchestrator-local`) are built by `release.yml` from the very Dockerfile, target
and arguments compose builds from source, but for the email prefill. What these checks cannot prove, and only
a release can: that the images are pushed, signed, scanned and pullable without an account, that Compose
falls back as documented, and how long a cold `up` takes.
"""

from __future__ import annotations

import pathlib
import re
from typing import Any

import yaml
from tranibor_core.publishing import IMAGE_COMPONENTS, LOCAL_IMAGE_COMPONENTS, PUBLISHING

ROOT = pathlib.Path(__file__).resolve().parents[2]
COMPOSE = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))
RELEASE = yaml.safe_load((ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8"))
#: The services that run this repository's own platform code.
PLATFORM = {"migrate", "api", "seed", "worker", "web", "keys", "litellm-config", "demo-fakes", "mcp-gateway"}
#: The image each is, as a component of the release (the API's, unless listed).
COMPONENT = {"worker": "orchestrator-local", "web": "web-local"}  # the others: api-local


def _published(image: str) -> tuple[str, str]:
    """The release component and the default version an image reference names, or fail."""
    prefix = re.escape(PUBLISHING.image(f"{PUBLISHING.image_prefix}-"))
    found = re.fullmatch(rf"{prefix}(?P<c>[a-z-]+):\$\{{TRANIBOR_VERSION:-(?P<v>[^}}]+)\}}", image)
    assert found, image
    return found.group("c"), found.group("v")


def _build_entries() -> dict[str, dict[str, Any]]:
    """Both build jobs' (ADR 0377: the API's image, which waits for the binaries, has its own)."""
    jobs = (RELEASE["jobs"][name] for name in ("images", "api-image"))
    return {str(i["image"]): dict(i) for job in jobs for i in job["strategy"]["matrix"]["include"]}


def test_every_platform_service_has_a_release_image_and_a_build_to_fall_back_on() -> None:
    services = COMPOSE["services"]
    assert set(services) >= PLATFORM
    published = {*IMAGE_COMPONENTS, *LOCAL_IMAGE_COMPONENTS}
    versions = set()
    for name in sorted(PLATFORM):
        service = services[name]
        component, version = _published(str(service["image"]))
        assert component == COMPONENT.get(name, "api-local"), name
        assert component in published, f"{name}: {component} is not an image the release publishes"
        versions.add(version)
        assert "pull_policy" not in service, f"{name}: a policy would stop the pull-then-build fallback"
        build = service.get("build")
        assert isinstance(build, dict), f"{name}: no `build:` to fall back on while the release lacks it"
        assert (ROOT / build["dockerfile"]).is_file(), name
    # Which release, `tests/dev/test_local_install.py` says.
    assert len(versions) == 1, f"one release for the platform's services, found {sorted(versions)}"
    assert COMPOSE["x-pulled-by-release-tag"] == ["TRANIBOR_VERSION"]


def test_every_image_compose_names_is_built_and_signed_by_the_release() -> None:
    release_matrix = RELEASE["jobs"]["images"]["strategy"]["matrix"]["image"]
    sign_matrix = RELEASE["jobs"]["manifest"]["strategy"]["matrix"]["image"]
    registry = PUBLISHING.image(f"{PUBLISHING.image_prefix}-")
    named = {
        _published(str(s["image"]))[0]
        for s in COMPOSE["services"].values()
        if str(s.get("image", "")).startswith(registry)
    }
    assert named == set(LOCAL_IMAGE_COMPONENTS), f"compose names {sorted(named)}: all three `-local` or none"
    for component in sorted(named):
        assert component in release_matrix, f"{component}: named by compose, not built by the release"
        assert component in sign_matrix, f"{component}: built but not signed"


def test_api_local_is_built_exactly_as_api_is() -> None:
    """One version of the three `-local` images per release: `api-local` is `api` under its own name."""
    entries = _build_entries()
    same = {k: v for k, v in entries["api"].items() if k != "image"}
    assert same == {k: v for k, v in entries["api-local"].items() if k != "image"}
    assert (entries["api-local"]["file"], entries["api-local"]["target"]) == ("docker/api.Dockerfile", "api")
    built = COMPOSE["services"]["api"]["build"]
    assert (built["dockerfile"], built["target"]) == ("docker/api.Dockerfile", "api")


def test_the_published_local_images_are_built_as_compose_builds_them() -> None:
    entries = _build_entries()
    worker = entries["orchestrator-local"]
    assert (worker["file"], worker["target"]) == ("docker/api.Dockerfile", "worker-local")
    built = COMPOSE["services"]["worker"]["build"]
    assert (built["dockerfile"], built["target"]) == (worker["file"], worker["target"])

    web = entries["web-local"]
    assert web["file"] == COMPOSE["services"]["web"]["build"]["dockerfile"] == "docker/web.Dockerfile"
    released = dict(line.split("=", 1) for line in str(web["args"]).split())
    compose = {k: str(v) for k, v in COMPOSE["services"]["web"]["build"]["args"].items() if v is not None}
    for key in ("TRANIBOR_API_URL", "NEXT_PUBLIC_DEV_LOGIN", "NEXT_PUBLIC_DEV_LOGIN_NEXT"):
        assert released[key] == compose[key], key
    # The email only prefills the login form: the release bakes none, a build from source keeps the prefill.
    assert "NEXT_PUBLIC_DEV_LOGIN_EMAIL" in compose
    assert set(released) == {"TRANIBOR_API_URL", "NEXT_PUBLIC_DEV_LOGIN", "NEXT_PUBLIC_DEV_LOGIN_NEXT"}


def test_the_production_images_stay_what_they_were() -> None:
    """The decision of #3219: development sign-in is baked into `web-local` ALONE. `web` has no build argument
    and `orchestrator` stays the `worker` target, without the Docker CLI and the socket's root user."""
    entries = _build_entries()
    assert "args" not in entries["web"]
    assert entries["web"]["target"] == ""
    assert entries["orchestrator"]["target"] == "worker"
    assert "args" not in entries["orchestrator"] and entries["api"]["args"] == ""
    dockerfile = (ROOT / "docker/web.Dockerfile").read_text(encoding="utf-8")
    assert "ARG NEXT_PUBLIC_DEV_LOGIN=false" in dockerfile, "the default build has no development sign-in"
    for key in ("TRANIBOR_DEV_LOGIN_ENABLED", "NEXT_PUBLIC_DEV_LOGIN"):
        for component in ("api", "orchestrator", "web"):
            assert key not in str(entries[component]), (component, key)


def test_the_release_passes_the_local_arguments_to_the_build() -> None:
    steps = RELEASE["jobs"]["images"]["steps"]
    assert RELEASE["jobs"]["api-image"]["steps"] == steps
    (build,) = [s for s in steps if str(s.get("uses", "")).startswith("docker/build-push-action")]
    assert "${{ matrix.args }}" in build["with"]["build-args"], "web-local's arguments never reach the build"
    assert "REVISION=${{ github.sha }}" in build["with"]["build-args"]


def test_the_from_source_path_is_the_one_the_ci_proves() -> None:
    """The `local-install` job builds and starts the install FROM SOURCE: the release's images cannot hold the
    change under test, and no second compose file exists any more."""
    workflow = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    job = workflow["jobs"]["local-install"]
    runs = "\n".join(str(step.get("run", "")) for step in job["steps"])
    assert "docker compose build" in runs
    assert "up -d --build" in runs
    assert "COMPOSE_FILE" not in str(job.get("env", {}))
    assert not (ROOT / "compose.build.yaml").exists()


def test_the_quick_start_says_how_to_build_and_what_the_pulled_console_asks() -> None:
    for page in ("README.md", "docs/getting-started.md", "docs/deployment.md", "docs/site/get-started.md"):
        text = (ROOT / page).read_text(encoding="utf-8")
        assert "compose.build.yaml" not in text, page
        assert "up --build" in text, page
        assert "TRANIBOR_ADMIN_EMAIL" in text, f"{page}: the pulled console asks for the email"

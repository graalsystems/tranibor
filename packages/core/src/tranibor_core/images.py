# SPDX-License-Identifier: Apache-2.0
"""The images an operator names for jobs and agents written in code (ADR 0056, ADR 0063).

A workflow or an agent version names an image, never pulls one: the operator decides, in a
`name -> reference` map, what may run. The API and the orchestrator read the same maps; the rules
live here so that they cannot drift apart.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

#: A reference that pins its content: `registry/name@sha256:<64 hex>`.
DIGEST_PINNED = re.compile(r"@sha256:[0-9a-f]{64}$")


def is_digest_pinned(reference: str) -> bool:
    return DIGEST_PINNED.search(reference) is not None


#: The `waiting.reason` of a container whose image is not on its node yet: while the kubelet pulls it
#: (`ContainerCreating`, or `PodInitializing` in a pod with init containers: a pod's status does not tell the
#: pull from the rest of the container's creation), or after a pull that failed.
IMAGE_PULL_FAILURES = frozenset({"ErrImagePull", "ImagePullBackOff"})
IMAGE_WAIT_REASONS = IMAGE_PULL_FAILURES | {"ContainerCreating", "PodInitializing"}


def image_wait_said(reason: str) -> str:
    """What is said of a pod whose container had not started when its time ran out, by its waiting reason."""
    if reason in IMAGE_PULL_FAILURES:
        return f"its image could not be pulled ({reason})"
    return f"its image was most likely still being pulled ({reason})"


def check_image_map(env_name: str, images: Mapping[str, str], *, require_digest: bool) -> None:
    """Refuses a map whose reference is empty or, when asked, not pinned by digest.

    A tag moves: with `require_digest`, what ran yesterday is what runs today, or the platform does
    not start. Raised as `ValueError` so that a settings validator can use it as it is.
    """
    for name, reference in images.items():
        if not reference.strip():
            raise ValueError(f"{env_name}: the image `{name}` has an empty reference")
        if require_digest and not is_digest_pinned(reference):
            raise ValueError(
                f"{env_name}: the image `{name}` is `{reference}`, not pinned by digest "
                "(`@sha256:...`); pin it, or set TRANIBOR_REQUIRE_IMAGE_DIGEST=false for a local setup"
            )


def named_image(images: Mapping[str, str], name: str) -> str | None:
    """The reference an image name maps to, or `None` when the operator did not name it."""
    return images.get(name)


#: The tag of a reference, before an optional digest: `registry:5000/name:0.22.0-quant@sha256:...`.
_TAG = re.compile(r"^[^@]*/[^/@:]+:(?P<tag>[^/@:]+)(?:@.*)?$|^[^@/]+:(?P<bare>[^/@:]+)(?:@.*)?$")
_VERSION = re.compile(r"^v?(\d+)\.(\d+)(?:\.(\d+))?(?![\d.])")


def parse_version(text: str) -> tuple[int, int, int] | None:
    """`0.22.0`, `v0.22` or `0.22.3-quant` as `(0, 22, 0)`; `None` when `text` does not start like one."""
    found = _VERSION.match(text.strip())
    if found is None:
        return None
    major, minor, patch = found.groups()
    return int(major), int(minor), int(patch or 0)


def image_runner_version(reference: str) -> tuple[int, int, int] | None:
    """The runner version a job image's tag declares, or `None` when it does not say.

    A job image is built FROM a pinned runner (ADR 0056) and tagged with that release: `...:0.22.0`,
    `...:0.22.0-quant@sha256:...`. A reference pinned by digest alone, or tagged `latest`, says nothing
    the platform can read without a registry call, so it is never refused for its version.
    """
    found = _TAG.match(reference)
    if found is None:
        return None
    return parse_version(found.group("tag") or found.group("bare") or "")


def runner_floor_refusal(name: str, reference: str, floor: str) -> str | None:
    """Why the job image `name` is older than the operator's `floor`, or `None` (not older, or unknown)."""
    if not floor.strip():
        return None
    minimum = parse_version(floor)
    if minimum is None:
        raise ValueError(f"the minimum runner version `{floor}` is not a version (`0.23.0`)")
    version = image_runner_version(reference)
    if version is None or version >= minimum:
        return None
    shown = ".".join(map(str, version))
    return (
        f"the job image `{name}` carries runner {shown}, older than the minimum {floor.strip()} "
        "this deployment declares (TRANIBOR_JOB_IMAGE_MIN_RUNNER_VERSION): rebuild it FROM a newer runner"
    )

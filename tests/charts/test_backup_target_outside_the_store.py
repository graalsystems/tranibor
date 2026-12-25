# SPDX-License-Identifier: Apache-2.0
"""A backup that copies the object store does not write into what it copies."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

CHART = Path(__file__).resolve().parents[2] / "charts" / "tranibor"


def _render(store: str, target: str, *more: str) -> subprocess.CompletedProcess[str]:
    sets = (
        "global.runner.executor=k8s_job",
        "backup.enabled=true",
        "backup.objectStore=true",
        "backup.target.kind=s3",
        "global.objectStore.secretRef=keys",
        "backup.target.s3.secretRef=keys",
        f"global.objectStore.url={store}",
        f"backup.target.s3.url={target}",
        *more,
    )
    command = ["helm", "template", "t", str(CHART), *(a for s in sets for a in ("--set", s))]
    return subprocess.run(command, capture_output=True, text=True, check=False)


@pytest.mark.parametrize(
    ("store", "target"),
    [
        ("s3://bucket", "s3://bucket/_backups"),
        ("s3://bucket/", "s3://bucket"),
        ("s3://bucket/files", "s3://bucket/files/_backups"),
    ],
)
def test_a_target_inside_the_store_is_refused(store: str, target: str) -> None:
    done = _render(store, target)
    assert done.returncode != 0 and "each backup would copy all the earlier ones" in done.stderr


@pytest.mark.parametrize(
    ("store", "target", "more"),
    [
        ("s3://bucket", "s3://bucket-backups", ()),
        ("s3://bucket/files", "s3://bucket/backups", ()),
        ("s3://bucket", "s3://bucket/x", ("backup.target.s3.endpoint=https://elsewhere.example",)),
    ],
)
def test_a_target_outside_it_is_rendered(store: str, target: str, more: tuple[str, ...]) -> None:
    done = _render(store, target, *more)
    assert done.returncode == 0, done.stderr

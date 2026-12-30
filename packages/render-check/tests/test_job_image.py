# SPDX-License-Identifier: Apache-2.0
"""The render check's job image is built FROM the runner image and leaves the runner as it was (ADR 0202,
ADR 0309 §6): the browser and LibreOffice live in that image only, never in the API's."""

from __future__ import annotations

import re
import shlex
import shutil
import subprocess
from pathlib import Path
from typing import Final

PACKAGE: Final = Path(__file__).parents[1]
ROOT: Final = PACKAGE.parents[1]
DOCKERFILE: Final = (PACKAGE / "Dockerfile").read_text(encoding="utf-8")


def test_the_image_is_built_from_the_runner_image_named_by_the_build() -> None:
    assert re.search(r"^ARG RUNNER_IMAGE$", DOCKERFILE, re.MULTILINE), (
        "no default: the release names the runner"
    )
    assert re.search(r"^FROM \$\{RUNNER_IMAGE\}$", DOCKERFILE, re.MULTILINE)


def test_the_runners_environment_is_left_unchanged() -> None:
    assert "/app/.venv/bin/python" in DOCKERFILE and "freeze" in DOCKERFILE
    assert "cmp /tmp/runner-before.txt /tmp/runner-after.txt" in DOCKERFILE
    assert "--require-hashes" in DOCKERFILE, "the checker's own environment, pinned"
    assert "tranibor-runner --help" in DOCKERFILE, "the runner still starts"
    assert DOCKERFILE.rstrip().splitlines()[-1] == "USER 1000", "the runner's user, last"


def test_the_image_holds_the_programs_the_checker_calls() -> None:
    for program in ("libreoffice-impress", "poppler-utils", "playwright install", "chromium"):
        assert program in DOCKERFILE
    assert "/usr/local/bin/tranibor-render-check" in DOCKERFILE, "on the runner's PATH"
    assert "tranibor-render-check --help" in DOCKERFILE and "soffice --version" in DOCKERFILE
    assert "/usr/local/bin/tranibor-visuals" in DOCKERFILE and "tranibor-visuals --help" in DOCKERFILE
    assert "ffmpeg -v error -encoders | grep -q libx264" in DOCKERFILE, "a reel is H.264 (ADR 0399)"
    assert "apps/api/src/tranibor_api/content/libs" in DOCKERFILE, "the libraries the content host serves"


def _make_command() -> list[str]:
    """The `uv export` of `make render-check-lock`, its output file left out (the test reads stdout)."""
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8").replace("\\\n", " ")
    target = re.search(r"^render-check-lock:.*\n\t\$\(UV\) (.+)$", makefile, re.M)
    assert target is not None, "the Makefile has no `render-check-lock` target"
    words = shlex.split(target.group(1))
    index = words.index("-o")
    assert words[index + 1] == "packages/render-check/requirements.txt"
    return ["uv", *words[:index], *words[index + 2 :]]


def test_the_requirements_are_what_the_lock_exports_each_pinned_by_hash() -> None:
    assert shutil.which("uv") is not None, "uv is the toolchain of this repository"
    exported = subprocess.run(
        [*_make_command(), "--offline"], cwd=ROOT, capture_output=True, text=True, check=False
    )
    assert exported.returncode == 0, exported.stderr[-3000:]
    text = (PACKAGE / "requirements.txt").read_text(encoding="utf-8")
    assert text == exported.stdout, "run `make render-check-lock` and commit"
    requirements = [
        line for line in text.replace("\\\n", " ").splitlines() if line and not line.startswith("#")
    ]
    assert {"playwright", "python-pptx"} <= {line.split("==")[0] for line in requirements}
    for line in requirements:
        assert re.search(r"--hash=sha256:[0-9a-f]{64}", line), line
    assert not [line for line in requirements if "tranibor" in line], "the workspace's own code is the wheel"

# SPDX-License-Identifier: Apache-2.0
"""The make job image is built FROM the render check's image, itself FROM the release's runner, and leaves
both environments as they were (ADR 0202, ADR 0309 §5): what a script imports lives in that image only."""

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
RENDER_CHECK: Final = (ROOT / "packages" / "render-check" / "Dockerfile").read_text(encoding="utf-8")


def test_the_image_is_built_from_the_render_check_image_which_is_built_from_the_runner() -> None:
    # No default: the release names it.
    assert re.search(r"^ARG RENDER_CHECK_IMAGE$", DOCKERFILE, re.MULTILINE)
    assert re.search(r"^FROM \$\{RENDER_CHECK_IMAGE\}$", DOCKERFILE, re.MULTILINE)
    assert re.search(r"^ARG RUNNER_IMAGE$", RENDER_CHECK, re.MULTILINE)
    assert re.search(r"^FROM \$\{RUNNER_IMAGE\}$", RENDER_CHECK, re.MULTILINE)


def test_the_runners_and_the_checkers_environments_are_left_unchanged() -> None:
    assert "cmp /tmp/runner-before.txt /tmp/runner-after.txt" in DOCKERFILE
    assert "cmp /tmp/render-check-before.txt /tmp/render-check-after.txt" in DOCKERFILE
    for python in ("/app/.venv/bin/python", "/opt/render-check/bin/python"):
        assert DOCKERFILE.count(f"freeze --python {python}") == 2, python
    assert "--require-hashes" in DOCKERFILE, "the script's own environment, pinned"
    assert "tranibor-runner --help" in DOCKERFILE, "the runner still starts"
    assert DOCKERFILE.rstrip().splitlines()[-1] == "USER 1000", "the runner's user, last"


def test_the_image_holds_what_a_script_imports_and_the_programs_of_the_render_check() -> None:
    assert "import pandas, openpyxl, pptx, docx, xlsxwriter" in DOCKERFILE
    assert "/usr/local/bin/tranibor-make" in DOCKERFILE and "tranibor-make --help" in DOCKERFILE
    assert "soffice --version" in DOCKERFILE and "pdftoppm -v" in DOCKERFILE
    assert "tranibor-render-check --help" in DOCKERFILE, "the headless browser's program is there"


def _make_command() -> list[str]:
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8").replace("\\\n", " ")
    target = re.search(r"^make-lock:.*\n\t\$\(UV\) (.+)$", makefile, re.M)
    assert target is not None, "the Makefile has no `make-lock` target"
    words = shlex.split(target.group(1))
    index = words.index("-o")
    assert words[index + 1] == "packages/make/requirements.txt"
    return ["uv", *words[:index], *words[index + 2 :]]


def test_the_requirements_are_what_the_lock_exports_each_pinned_by_hash() -> None:
    assert shutil.which("uv") is not None, "uv is the toolchain of this repository"
    exported = subprocess.run(
        [*_make_command(), "--offline"], cwd=ROOT, capture_output=True, text=True, check=False
    )
    assert exported.returncode == 0, exported.stderr[-3000:]
    text = (PACKAGE / "requirements.txt").read_text(encoding="utf-8")
    assert text == exported.stdout, "run `make make-lock` and commit"
    requirements = [
        line for line in text.replace("\\\n", " ").splitlines() if line and not line.startswith("#")
    ]
    names = {line.split("==")[0] for line in requirements}
    assert {"pandas", "openpyxl", "python-pptx", "python-docx", "xlsxwriter"} <= names
    for line in requirements:
        assert re.search(r"--hash=sha256:[0-9a-f]{64}", line), line
    assert not [line for line in requirements if "tranibor" in line], "the workspace's own code is the wheel"

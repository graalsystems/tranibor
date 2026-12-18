# SPDX-License-Identifier: Apache-2.0
"""No page is ever opened in the API's process (ADR 0309 §6, S97-04; ADR 0301 §12).

The render check opens a revision in a headless Chromium and draws an Office export with LibreOffice and
Poppler: three programs that run what a model wrote. They live in the `render-check` job image only, built
FROM the runner (`packages/render-check/Dockerfile`), and run in a pod with no network. The API and the
workers hand the pod its input and read its answer; they never import a browser library or the checker, and
never name one of those programs, which is what starting them in their own process would take.
"""

from __future__ import annotations

import ast
import re
import tomllib
from pathlib import Path
from typing import Final

ROOT: Final = Path(__file__).resolve().parents[2]
#: What runs in the API's and the workers' processes.
SERVERS: Final = (ROOT / "apps" / "api" / "src", ROOT / "apps" / "orchestrator" / "src")
FORBIDDEN_MODULES: Final = ("playwright", "pyppeteer", "selenium", "tranibor_render_check")
#: A program that would open or draw a document, named in a string the code could start.
PROGRAMS: Final = re.compile(
    r"\b(chromium|chrome|headless_shell|soffice|libreoffice|pdftoppm|unoconv)\b", re.I
)
FORBIDDEN_DISTRIBUTIONS: Final = ("playwright", "pyppeteer", "selenium", "tranibor-render-check")


def _sources() -> list[Path]:
    return [path for source in SERVERS for path in sorted(source.rglob("*.py"))]


def _imports(tree: ast.AST) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.add(node.module.split(".")[0])
        elif isinstance(node, ast.Import):
            found.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", None)) in {
            "import_module",
            "__import__",
        }:
            found.update(
                arg.value.split(".")[0]
                for arg in node.args[:1]
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str)
            )
    return found


def _programs_named(tree: ast.AST) -> set[str]:
    """Programs named in a string that is not a docstring: what a process could be started with."""
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef)
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
    }
    return {
        match.group(1).lower()
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings
        for match in PROGRAMS.finditer(node.value)
    }


def test_the_scan_sees_the_servers() -> None:
    sources = _sources()
    assert len(sources) > 100, "the scan found nothing to scan"
    assert any(path.name == "render_checks.py" for path in sources), "the API's side of the check is scanned"


def test_the_api_and_the_workers_import_no_browser_and_not_the_checker() -> None:
    offenders = sorted(
        f"{path.relative_to(ROOT)}: {', '.join(sorted(found))}"
        for path in _sources()
        if (found := _imports(ast.parse(path.read_text(encoding="utf-8"))) & set(FORBIDDEN_MODULES))
    )
    assert offenders == []


def test_the_api_and_the_workers_name_no_program_that_opens_a_document() -> None:
    offenders = sorted(
        f"{path.relative_to(ROOT)}: {', '.join(sorted(found))}"
        for path in _sources()
        if (found := _programs_named(ast.parse(path.read_text(encoding="utf-8"))))
    )
    assert offenders == []


def test_the_servers_distributions_do_not_depend_on_a_browser() -> None:
    offenders: list[str] = []
    for project in (
        ROOT / "apps" / "api" / "pyproject.toml",
        ROOT / "apps" / "orchestrator" / "pyproject.toml",
    ):
        data = tomllib.loads(project.read_text(encoding="utf-8"))["project"]
        requirements = list(data.get("dependencies", []))
        for extra in data.get("optional-dependencies", {}).values():
            requirements.extend(extra)
        for requirement in requirements:
            name = re.split(r"[\s;<>=!~\[]", requirement.strip(), maxsplit=1)[0].lower()
            if name in FORBIDDEN_DISTRIBUTIONS:
                offenders.append(f"{project.relative_to(ROOT)}: {requirement}")
    assert offenders == []


def test_the_api_and_worker_image_installs_neither_the_checker_nor_its_browser_library() -> None:
    """The workspace installs the checker for its tests; the image that runs the API and the workers syncs the
    whole workspace, so it leaves both out by name."""
    dockerfile = (ROOT / "docker" / "api.Dockerfile").read_text(encoding="utf-8").replace("\\\n", " ")
    (sync,) = [line for line in dockerfile.splitlines() if "uv sync" in line and "--all-packages" in line]
    for package in ("tranibor-render-check", "playwright"):
        assert f"--no-install-package {package}" in sync, package


def test_the_guard_would_see_an_import_and_a_program() -> None:
    planted = ast.parse(
        '"""Opens pages with chromium."""\n'
        "import playwright.async_api\n"
        "from tranibor_render_check.cli import main\n"
        "importlib.import_module('pyppeteer')\n"
        "subprocess.run(['soffice', '--headless'])\n"
    )
    assert _imports(planted) >= {"playwright", "tranibor_render_check", "pyppeteer"}
    assert _programs_named(planted) == {"soffice"}, "a docstring names, it does not start"

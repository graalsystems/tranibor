"""`tranibor local` drives Compose by subprocess and imports no server module (ADR 0243 §1, §2).

The CLI starts and stops a personal installation and its runner as separate processes; it never runs a
tool, a model or an agent in its own process, and it holds no model key. So importing `tranibor_cli.local`,
with every one of its submodules, in a fresh interpreter must leave none of these in `sys.modules`:

- the entries of `FORBIDDEN_MODULES`, read from `tools/cli_binary/build.py` (the binary's build fails on
  one too: `forbidden_in`), never copied here, so the two lists cannot drift apart;
- `tranibor_runner` and `tranibor_outpost`: the runner is a process of its own, started, not imported;
- the Docker SDK (`docker`): Compose is driven by subprocess, against the Docker Engine or Podman's socket.

The check lives in a subprocess because the test process itself has imported half the workspace.
"""

from __future__ import annotations

import ast
import json
import pkgutil
import subprocess
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "tools" / "cli_binary" / "build.py"
#: What the CLI's `local` commands also never import, beside the build's list (ADR 0243 §1).
ALSO_FORBIDDEN = ("tranibor_runner", "tranibor_outpost", "docker")
LOCAL = ROOT / "packages" / "cli" / "src" / "tranibor_cli" / "local"


def forbidden_modules() -> tuple[str, ...]:
    """`FORBIDDEN_MODULES` of the binary's build, read from its source, not imported (it is a script)."""
    for node in ast.parse(BUILD.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and any(
            getattr(t, "id", "") == "FORBIDDEN_MODULES" for t in node.targets
        ):
            value = ast.literal_eval(node.value)
            assert value and all(isinstance(name, str) for name in value)
            return tuple(value)
    raise AssertionError(f"{BUILD} has no FORBIDDEN_MODULES")


def held(modules: list[str], names: tuple[str, ...]) -> list[str]:
    """The entries of `modules` that are one of `names` or below it."""
    return sorted({m for m in modules if any(m == n or m.startswith(f"{n}.") for n in names)})


#: Imports every submodule of `tranibor_cli.local`, then prints what `sys.modules` holds.
PROBE = textwrap.dedent(
    """
    import importlib, json, pkgutil, sys
    import tranibor_cli.local as local
    imported = ["tranibor_cli.local"]
    for info in pkgutil.walk_packages(local.__path__, "tranibor_cli.local."):
        importlib.import_module(info.name)
        imported.append(info.name)
    print(json.dumps({"imported": imported, "modules": sorted(sys.modules)}))
    """
)


def probe() -> dict[str, list[str]]:
    done = subprocess.run(
        [sys.executable, "-I", "-c", PROBE], check=False, capture_output=True, text=True, cwd=ROOT
    )
    assert done.returncode == 0, done.stderr
    result: dict[str, list[str]] = json.loads(done.stdout.splitlines()[-1])
    return result


def test_the_local_commands_import_no_server_module() -> None:
    names = (*forbidden_modules(), *ALSO_FORBIDDEN)
    assert {"tranibor_api", "tranibor_orchestrator", "sqlalchemy", "temporalio"} <= set(names)
    found = probe()
    assert len(found["imported"]) >= 5, (
        f"the local package holds too little to be the story's: {found['imported']}"
    )
    assert held(found["modules"], names) == []


def test_the_probe_sees_a_forbidden_module_when_one_is_imported() -> None:
    """The check is not blind: a module that imports `sqlalchemy` is reported, one that does not is not."""
    modules = ["tranibor_cli.local", "sqlalchemy", "sqlalchemy.orm", "sqlalchemyx", "dockerfile"]
    assert held(modules, ("sqlalchemy", "docker")) == ["sqlalchemy", "sqlalchemy.orm"]
    assert held(["httpx", "typer"], ("sqlalchemy", "docker")) == []


def test_no_local_source_names_a_forbidden_module() -> None:
    """The text of every module under `tranibor_cli/local`, so a lazy import (inside a function, which the
    probe above does not run) is found too."""
    names = (*forbidden_modules(), *ALSO_FORBIDDEN)
    sources = sorted(LOCAL.rglob("*.py"))
    assert sources, "no local source"
    offenders: list[str] = []
    for path in sources:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            modules = (
                [node.module or ""] if isinstance(node, ast.ImportFrom) and node.level == 0
                else [alias.name for alias in node.names] if isinstance(node, ast.Import)
                else []
            )  # fmt: skip
            offenders += [f"{path.name}: {m}" for m in modules if held([m], names)]
    assert offenders == []


def test_the_local_package_is_found_by_the_walk() -> None:
    assert {"engine", "release", "status"} <= {m.name for m in pkgutil.iter_modules([str(LOCAL)])}

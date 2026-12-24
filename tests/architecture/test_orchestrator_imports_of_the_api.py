"""The orchestrator depends on the API less and less: today's imports are frozen (ADR 0099)."""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ORCHESTRATOR_SRC = ROOT / "apps" / "orchestrator" / "src"

# Measured at 87ea1831d. Lower it in the PR that removes imports; raise it only for a mechanical
# rename that splits an existing statement, saying so in the PR body, or by amending ADR 0099.
# S47-33: +3 (the stage helpers repeat three imports); S83-05b: -4 (the release train left for its plugin).
# S86-04: -4 (stage_tools imports the database models once, at the top, not in five functions).
# ADR 0225: +1 (the worker installs the organisations' Temporal data keys), and the ceiling lowered from
# 152 to the count, which had fallen below it.
# S91-26: +2 (the content guard reads the passages a run was served and writes its security events).
# S89-83, S89-68: +1 (placement reads the accepted holder; the notices activity queues for the person).
# S89-92: +1 (placement reads which providers a run's work owner lent a subscription of, ADR 0297; the
# start of the run opens it through an import that was already there).
# S97-04: +2 (the render check's activity mints its pod's run token and reads and settles the check on the
# revision, as the account check's activity does).
# S106-13: +1 (`mint_run_key` asks the data policy's check, the API's one computation of what a run can reach;
# a copy in the orchestrator would be a second interpretation of grants).
# S110-10: +2 -3 (the organisation's limit of agents counts and ranks through two imports of `agent_places`;
# `base` and `stage_refusals` import the secret store and the agents' spend once, at the top, not in five
# functions).
CEILING = 154

HTTP_LAYER = (
    "tranibor_api.routers",
    "tranibor_api.deps",
    "tranibor_api.main",
    "tranibor_api.mcp",
    "tranibor_api.a2a",
    "fastapi",
)


def _is_api(name: str) -> bool:
    return name == "tranibor_api" or name.startswith("tranibor_api.")


def imported_modules(root: Path) -> list[str]:
    """Every absolute module named by an import statement under `root`, one entry per alias."""
    modules: list[str] = []
    for path in root.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                modules.append(node.module)
                if _is_api(node.module):
                    modules.extend(f"{node.module}.{alias.name}" for alias in node.names)
            elif isinstance(node, ast.Import):
                modules.extend(alias.name for alias in node.names)
    return modules


def count_api_imports(root: Path) -> int:
    """Count the `tranibor_api` import statements under `root` (one per `from`, one per alias)."""
    count = 0
    for path in root.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom):
                if node.level == 0 and node.module and _is_api(node.module):
                    count += 1
            elif isinstance(node, ast.Import):
                count += sum(1 for alias in node.names if _is_api(alias.name))
    return count


def test_the_orchestrator_imports_no_more_of_the_api() -> None:
    count = count_api_imports(ORCHESTRATOR_SRC)
    assert count <= CEILING, (
        f"apps/orchestrator imports tranibor_api {count} times, the ceiling is {CEILING}: "
        "a new import is refused (ADR 0099: move shared code to packages/core)"
    )


def http_layer_imports(root: Path) -> list[str]:
    """The HTTP-layer modules imported under `root`, `from tranibor_api import deps` included."""
    return sorted(
        {
            module
            for module in imported_modules(root)
            if any(module == banned or module.startswith(banned + ".") for banned in HTTP_LAYER)
        }
    )


def test_the_orchestrator_never_imports_the_http_layer() -> None:
    offenders = http_layer_imports(ORCHESTRATOR_SRC)
    assert not offenders, f"the orchestrator imports the HTTP layer: {offenders} (ADR 0099)"


def test_the_counter_sees_both_import_forms(tmp_path: Path) -> None:
    (tmp_path / "sample.py").write_text(
        "from tranibor_api.db import x\nimport tranibor_api.config\nimport os\n", encoding="utf-8"
    )
    assert count_api_imports(tmp_path) == 2


def test_the_http_layer_ban_sees_every_form(tmp_path: Path) -> None:
    (tmp_path / "bad.py").write_text(
        "from tranibor_api.routers import a\nfrom tranibor_api import deps, main\nimport fastapi\n",
        encoding="utf-8",
    )
    assert http_layer_imports(tmp_path) == [
        "fastapi",
        "tranibor_api.deps",
        "tranibor_api.main",
        "tranibor_api.routers",
        "tranibor_api.routers.a",
    ]
    clean = tmp_path / "clean"
    clean.mkdir()
    (clean / "ok.py").write_text(
        "from tranibor_api.db import x\nfrom tranibor_api import config\nimport os\n",
        encoding="utf-8",
    )
    assert http_layer_imports(clean) == []

# SPDX-License-Identifier: Apache-2.0
"""`tranibor-make` and a recipe that names tools (ADR 0334 §2, S102-02): the script gets the bridge's socket
and the client's directory, nothing else of the runner; a recipe without tools runs exactly as before. The
whole path, runner and bridge included, is `packages/runner/tests/test_recipe_tools_bridge.py`."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from tranibor_core import make as shared
from tranibor_make import cli

TOOLS = [{"connector": "ledger", "operations": ["list_expenses"]}]
#: The generated client's package, as the runner names it (`tool_scripts.PACKAGE`); any name does here.
CLIENT = "recipe_client"
SCRIPT = "open('ran.txt', 'w').write('ran')\nopen('out/page.html', 'w').write('<p>made</p>')\n"


def _workspace(tmp_path: Path, *, tools: list[dict[str, Any]] | None, client: bool = True) -> Path:
    run = tmp_path / ".tranibor"
    (run / "inputs").mkdir(parents=True)
    fields: dict[str, Any] = {"question": "A page", "script": SCRIPT}
    if tools is not None:
        fields["tools"] = tools
    (run / "fields.json").write_text(json.dumps(fields))
    if client:
        package = run / cli.TOOLS / CLIENT
        package.mkdir(parents=True)
        (package / "__init__.py").write_text("")
        (run / cli.TOOLS / "INDEX.md").write_text("# The tools of this run\n")
    return tmp_path


class _Ran:
    def __init__(self) -> None:
        self.argv: list[str] = []
        self.env: dict[str, str] = {}

    def __call__(self, argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        self.argv, self.env = list(argv), dict(kwargs["env"])
        (Path(kwargs["cwd"]) / "out" / "page.html").write_text("<p>made</p>")
        return subprocess.CompletedProcess(argv, 0, "", "")


def test_the_names_match_the_platforms() -> None:
    assert cli.TOOLS_SOCKET_VARIABLE == shared.TOOLS_SOCKET_VARIABLE
    assert cli.TOOLS == shared.TOOLS_CLIENT_DIR


def test_a_recipe_without_tools_runs_as_before(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ran = _Ran()
    monkeypatch.setattr(cli.subprocess, "run", ran)
    workspace = _workspace(tmp_path, tools=None)

    made = cli.make(workspace, python="python3", timeout_s=5, socket="/w/.tranibor/bridge/tools.sock")

    assert made["outputs"]["made"]["status"] == "made"
    assert ran.argv == ["python3", "-I", cli.SCRIPT], "no bootstrap"
    assert ran.env == cli._environment(workspace / ".tranibor" / "make"), "no socket, no client's directory"
    assert cli.TOOLS_SOCKET_VARIABLE not in ran.env and cli.TOOLS_DIR_VARIABLE not in ran.env
    assert not (workspace / ".tranibor" / "make" / cli.TOOLS).exists(), "no client copied"


def test_a_recipe_with_tools_gets_two_paths_and_the_bootstrap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TRANIBOR_RUN_TOKEN", "run-token-of-the-job")  # gitleaks:allow
    ran = _Ran()
    monkeypatch.setattr(cli.subprocess, "run", ran)
    workspace = _workspace(tmp_path, tools=TOOLS)
    work = workspace / ".tranibor" / "make"

    made = cli.make(workspace, python="python3", timeout_s=5, socket="/w/.tranibor/bridge/tools.sock")

    assert made["outputs"]["made"]["status"] == "made"
    assert ran.argv == ["python3", "-I", "-c", cli.BOOTSTRAP, cli.SCRIPT]
    added = set(ran.env) - set(cli._environment(work))
    assert added == {cli.TOOLS_SOCKET_VARIABLE, cli.TOOLS_DIR_VARIABLE}
    assert ran.env[cli.TOOLS_SOCKET_VARIABLE] == "/w/.tranibor/bridge/tools.sock"
    assert ran.env[cli.TOOLS_DIR_VARIABLE] == str(work / cli.TOOLS)
    assert "run-token-of-the-job" not in json.dumps(ran.env)
    assert (work / cli.TOOLS / CLIENT / "__init__.py").is_file(), "the client beside the script"
    assert (work / cli.TOOLS / "INDEX.md").is_file()


@pytest.mark.parametrize(("socket", "client"), [(None, True), ("/w/.tranibor/bridge/tools.sock", False)])
def test_a_recipe_with_tools_and_no_bridge_is_a_make_that_says_so(
    tmp_path: Path, socket: str | None, client: bool
) -> None:
    workspace = _workspace(tmp_path, tools=TOOLS, client=client)

    made = cli.make(workspace, python=sys.executable, timeout_s=5, socket=socket)["outputs"]["made"]

    assert made["status"] == "failed" and made["exit_code"] == cli.NOT_RUN
    assert "the recipe names tools" in str(made["error"]) and "not run" in str(made["error"])
    assert not (workspace / ".tranibor" / "make" / "ran.txt").exists(), "the script was not run"


def test_the_bootstrap_makes_the_client_importable_despite_isolated_mode(tmp_path: Path) -> None:
    """`-I` reads no `PYTHONPATH` and does not put the script's directory first: the bootstrap does, and the
    script runs as `__main__` under its own file name, which the client digests."""
    (tmp_path / "tools" / CLIENT).mkdir(parents=True)
    (tmp_path / "tools" / CLIENT / "__init__.py").write_text("NAME = 'client'\n")
    (tmp_path / cli.SCRIPT).write_text(
        f"import sys, {CLIENT}\nprint({CLIENT}.NAME, __name__, sys.modules['__main__'].__file__)\n"
    )
    done = subprocess.run(
        [sys.executable, "-I", "-c", cli.BOOTSTRAP, cli.SCRIPT],
        cwd=tmp_path,
        env={cli.TOOLS_DIR_VARIABLE: str(tmp_path / "tools"), "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ["client", "__main__", cli.SCRIPT]

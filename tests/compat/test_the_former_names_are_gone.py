"""ADR 0176 R2 and R4 closed in 0.32.0: the former import names and environment variables are gone.

R2 kept a `choregos_<x>` import alias of every `tranibor_<x>` package (the `compat/choregos-<x>` empty
wheels and the meta-path finder of `tranibor_contracts._compat`) for the enterprise edition and the
plugins, which have moved. R4 adopted each `CHOREGOS_X` variable as `TRANIBOR_X` when a package was
imported, and handed every process the platform starts both names. Each test below turns red if one of
them comes back: an old import that resolves, a shim distribution built with the release, a former
variable whose value reaches a setting.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

#: The thirteen packages R2 renamed, by their former module name (`quant` and `ontology` left the core).
FORMER_MODULES = (
    "choregos_contracts",  # compat-ok
    "choregos_core",  # compat-ok
    "choregos_adapters",  # compat-ok
    "choregos_runner",  # compat-ok
    "choregos_tools_mcp",  # compat-ok
    "choregos_playbooks",  # compat-ok
    "choregos_cli",  # compat-ok
    "choregos_api",  # compat-ok
    "choregos_orchestrator",  # compat-ok
    "choregos_agent_sdk",  # compat-ok
    "choregos_outpost",  # compat-ok
)


@pytest.mark.parametrize("module", FORMER_MODULES)
def test_a_former_import_name_resolves_to_nothing(module: str) -> None:
    import tranibor_contracts  # noqa: F401 - the package that installed the aliases' finder

    assert importlib.util.find_spec(module) is None, f"`import {module}` still resolves"


def test_the_alias_machinery_is_gone() -> None:
    assert importlib.util.find_spec("tranibor_contracts._compat") is None
    assert not [f for f in sys.meta_path if type(f).__module__.startswith("tranibor_contracts")]


def test_no_shim_distribution_is_built_or_installed() -> None:
    """`uv build --all-packages` builds every workspace member, and the images sync the workspace: a
    `compat/` member would be released and installed again."""
    assert not (ROOT / "compat").exists()
    root = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    former = re.compile(r"^choregos-(?!workspace$)")  # compat-ok: the workspace's own name stays (R2)
    assert not [d for d in root["project"]["dependencies"] if former.match(d)]
    assert not [s for s in root["tool"]["uv"]["sources"] if former.match(s)]
    assert not [m for m in root["tool"]["uv"]["workspace"]["members"] if m.startswith("compat")]
    lock = (ROOT / "uv.lock").read_text(encoding="utf-8")
    assert re.findall(r'^name = "(choregos-[a-z-]+)"$', lock, re.M) == ["choregos-workspace"]  # compat-ok
    for dockerfile in sorted((ROOT / "docker").glob("*.Dockerfile")):
        assert "COPY compat" not in dockerfile.read_text(encoding="utf-8"), dockerfile.name


def test_importing_the_platform_adopts_no_former_variable(tmp_path: Path) -> None:
    """In a fresh process, as a pod starts: the former names are set, the packages are imported, and
    neither the environment nor a settings class sees their value under the new name; the process says
    which variable to set instead."""
    script = (
        "import json, os\n"
        "import tranibor_contracts, tranibor_core, tranibor_adapters\n"
        "from tranibor_runner.config import RunnerSettings\n"
        "settings = RunnerSettings()\n"
        "seen = sorted(k for k in os.environ if k.startswith('TRANIBOR_'))\n"
        "print(json.dumps({'env': seen, 'run_id': settings.run_id, 'api_url': settings.api_url}))\n"
    )
    former = "CHOREGOS_"  # compat-ok
    environ = {k: v for k, v in os.environ.items() if not k.startswith(("TRANIBOR_", former))}
    environ[former + "RUN_ID"] = "run-former"
    environ[former + "API_URL"] = "http://former.invalid"
    done = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        env=environ,
        cwd=tmp_path,
        check=False,
        timeout=120,
    )
    assert done.returncode == 0, done.stderr
    seen = json.loads(done.stdout.strip().splitlines()[-1])
    assert seen["env"] == [], "a former variable was adopted under the new name"
    assert seen["run_id"] == "", "the runner read the former run id"
    assert seen["api_url"] == "http://localhost:8000/api/v1/internal", "the runner read the former API URL"
    for name in (former + "RUN_ID", former + "API_URL"):
        assert f"{name} is no longer read" in done.stderr, done.stderr

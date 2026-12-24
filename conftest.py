"""Root conftest: one PostgreSQL database per pytest-xdist worker.

The suites that run on PostgreSQL (`TRANIBOR_TEST_DATABASE_URL`) reset the schema of the database
they are given, so two workers cannot share one. Each worker takes its own, `<name>_gw0`,
`<name>_gw1`, ... created beside the configured one, and the variable is rewritten before any
test module reads it (`PG_URL` constants are evaluated at import). Without xdist nothing changes.

It runs when this file is imported, not in `pytest_configure`: the conftests of the directories
named on the command line are imported before any `pytest_configure`, and they read the variable.

The `software-delivery` plugin's extension is registered for the whole suite (`_software_delivery`).

Every test also leaves structlog's configuration as it found it, its processors list the same
instance (`kept_structlog_configuration`), and what an extension declared still declared: its effects
(`kept_declared_effects`) and what it added to the API's seams (`kept_declared_extensions`).
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
import shutil
import sys
import tempfile
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any

import pytest
from tranibor_testkit.kept_yaml import keep_yaml

# A test that hangs is named and its worker ends, when `TRANIBOR_TEST_TIMEOUT_S` is set (the nightly sets it).
pytest_plugins = ["tranibor_testkit.hang_watch"]

#: The advisory lock that serialises `CREATE DATABASE`: copying `template1` fails when another
#: session creates a database from it at the same moment.
_CREATE_DATABASE_LOCK = 4_204_201


async def _ensure_database(url: str, name: str) -> None:
    import asyncpg

    connection = await asyncpg.connect(url.replace("postgresql+asyncpg://", "postgresql://"))
    try:
        await connection.execute(f"SELECT pg_advisory_lock({_CREATE_DATABASE_LOCK})")
        if not await connection.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", name):
            await connection.execute(f'CREATE DATABASE "{name}"')
        await connection.execute(f"SELECT pg_advisory_unlock({_CREATE_DATABASE_LOCK})")
    finally:
        await connection.close()


def _own_database_per_worker() -> None:
    worker = os.environ.get("PYTEST_XDIST_WORKER")
    url = os.environ.get("TRANIBOR_TEST_DATABASE_URL", "")
    # Imported twice (a second import path), it must not suffix the name twice.
    if (
        not worker
        or not url.startswith("postgresql")
        or os.environ.get("TRANIBOR_TEST_DATABASE_WORKER") == worker
    ):
        return
    from sqlalchemy.engine import make_url

    own = make_url(url).set(database=f"{make_url(url).database}_{worker}")
    asyncio.run(_ensure_database(url, str(own.database)))
    os.environ["TRANIBOR_TEST_DATABASE_URL"] = own.render_as_string(hide_password=False)
    os.environ["TRANIBOR_TEST_DATABASE_WORKER"] = worker


_own_database_per_worker()


def _software_delivery() -> None:
    """The `software-delivery` plugin's extension, registered as the API and the worker register it at
    start-up (ADR 0181, round C2): the suite's workflows name its gates. A run of the core's suite with
    the plugin uninstalled (round D) finds no module, and registers nothing."""
    try:
        from tranibor_software_delivery.extension import register
    except ImportError:
        return
    register()


# The YAML texts the suites read over and over are parsed once per process. Before the extension below, which
# reads the plugin's files.
keep_yaml()
_software_delivery()


@contextlib.contextmanager
def kept_structlog_configuration() -> Iterator[None]:
    """structlog's configuration as it was before, whatever ran inside: the same processors list,
    its contents put back, and the same factory, wrapper, context class and caching.

    A logger cached at first use keeps the processors list it was created with, and
    `structlog.testing.capture_logs` empties and fills the *current* list in place: it captures a
    cached logger only while the two are one list. A test that left another list behind
    (`structlog.reset_defaults()`, a `configure` with a new list), or a writer pointing at its own
    buffer, used to empty the captures of the tests run after it in the same worker (#1717).
    """
    import structlog

    config = structlog.get_config()
    processors = config["processors"]
    contents = list(processors)
    try:
        yield
    finally:
        processors[:] = contents
        structlog.configure(
            processors=processors,
            wrapper_class=config["wrapper_class"],
            context_class=config["context_class"],
            logger_factory=config["logger_factory"],
            cache_logger_on_first_use=config["cache_logger_on_first_use"],
        )


@pytest.fixture(autouse=True)
def _structlog_configuration_put_back() -> Iterator[None]:
    with kept_structlog_configuration():
        yield


@pytest.fixture
def structlog_configuration_kept() -> Callable[[], AbstractContextManager[None]]:
    """The context manager every test runs in, for a test that proves it."""
    return kept_structlog_configuration


@contextlib.contextmanager
def kept_declared_effects() -> Iterator[None]:
    """The governed actions' effects declared before are declared after, whatever ran inside.

    A test of the actions ends with `effects.reset()`, which leaves the core's effects only. An extension
    declares its own once per process: `gitops.sync` was gone for every test that came later on the same
    worker, and publishing a template that deploys was refused (`unknown effect`), in some orders only.
    What a test adds is its own to remove, and nothing is imported for a test that has no effect.
    """
    module = sys.modules.get("tranibor_api.effects")
    declared = dict(module._EFFECTS) if module else {}
    policies = dict(module._POLICIES) if module else {}
    try:
        yield
    finally:
        if module:
            for name, execute in declared.items():
                module._EFFECTS.setdefault(name, execute)
            for name, policy in policies.items():
                module._POLICIES.setdefault(name, policy)


@pytest.fixture(autouse=True)
def _declared_effects_put_back() -> Iterator[None]:
    with kept_declared_effects():
        yield


@pytest.fixture
def declared_effects_kept() -> Callable[[], AbstractContextManager[None]]:
    """The context manager every test runs in, for a test that proves it."""
    return kept_declared_effects


def _extension_registries() -> dict[str, list[Any] | dict[str, Any]]:
    """The registries of `tranibor_api.extensions`: every list or dict it holds under a private constant's
    name, found rather than listed so a new one is kept too. Nothing is imported for a test that has none."""
    module = sys.modules.get("tranibor_api.extensions")
    return {
        name: value
        for name, value in (vars(module).items() if module else ())
        if re.fullmatch(r"_[A-Z][A-Z_]*", name) and isinstance(value, (list, dict))
    }


def _put_back(registry: list[Any] | dict[str, Any], before: list[Any] | dict[str, Any]) -> None:
    """What `before` held is in `registry` again, in its order; what was added since stays."""
    if isinstance(registry, list):
        registry[:] = [*before, *(item for item in registry if item not in before)]
        return
    assert isinstance(before, dict)
    for key, value in before.items():
        if isinstance(value, dict):  # the gesture checks: one dict per gesture, emptied in place
            _put_back(registry.setdefault(key, {}), value)
        else:
            registry.setdefault(key, value)


@contextlib.contextmanager
def kept_declared_extensions() -> Iterator[None]:
    """What the extensions declared on the API's seams before is declared after, whatever ran inside (#3243).

    A test of a seam ends with `extensions.reset()`, which empties every registry. The plugin's extension is
    registered once per process, so the routers and readiness items it declared were gone for every test that
    came later on the same worker, in some orders only.
    """
    before: dict[str, list[Any] | dict[str, Any]] = {
        name: list(value)
        if isinstance(value, list)
        else {key: dict(held) if isinstance(held, dict) else held for key, held in value.items()}
        for name, value in _extension_registries().items()
    }
    try:
        yield
    finally:
        registries = _extension_registries()
        for name, held in before.items():
            _put_back(registries[name], held)


@pytest.fixture(autouse=True)
def _declared_extensions_put_back() -> Iterator[None]:
    with kept_declared_extensions():
        yield


@pytest.fixture
def declared_extensions_kept() -> Callable[[], AbstractContextManager[None]]:
    """The context manager every test runs in, for a test that proves it."""
    return kept_declared_extensions


@pytest.fixture(autouse=True)
def _runner_git_dirs(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Path]:
    """The runner keeps its git directory outside the tree (S65-04c, ADR 0146 section 5), by default under
    the fixed `/var/tmp/tranibor-git`: owned by whichever account ran it first, so a test that reaches the
    runner (the runner's own, the orchestrator's `test_remote_agent_runner_seam`) failed with `Permission
    denied` on a shared machine (#2011). Every test points the root into its own temporary directory instead;
    the production default is untouched. `tests/test_runner_git_dir_in_tests.py` guards it.

    The directory is removed when the test ends (#2798): pytest's retention policy only knows `tmp_path`, so a
    directory made here stayed for the 3 runs pytest keeps, one per test, with whatever the runner cloned
    in it.
    """
    # Not `mktemp("git-dirs")`: its number is the highest existing one plus one, so once the previous test's
    # root is removed the next test gets the same name back (git-dirs0), and a test cannot tell a fresh root
    # from a reused one. A random suffix never repeats.
    root = Path(tempfile.mkdtemp(prefix="git-dirs-", dir=tmp_path_factory.getbasetemp()))
    monkeypatch.setenv("TRANIBOR_RUNNER_GIT_DIR_ROOT", str(root))
    try:
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)


#: The neutral git configuration (an identity, no signing), constant: written once per session.
_NEUTRAL_GIT_CONFIG = (
    "[user]\n\tname = test\n\temail = test@example.org\n"
    "[commit]\n\tgpgsign = false\n[tag]\n\tgpgsign = false\n"
    "[init]\n\tdefaultBranch = main\n"
)


@pytest.fixture(scope="session")
def _neutral_git_config(tmp_path_factory: pytest.TempPathFactory) -> Path:
    config = tmp_path_factory.mktemp("git-config") / "gitconfig"
    config.write_text(_NEUTRAL_GIT_CONFIG, encoding="utf-8")
    return config


@pytest.fixture(autouse=True)
def _git_independent_of_the_developers_config(
    _neutral_git_config: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every `git` a test runs ignores the machine's git configuration (#1897): a global
    `commit.gpgsign=true` with no usable key failed every `git commit` in a temporary repository
    (exit 128) on a developer machine while CI was green. The global file is replaced by a neutral one
    (an identity, no signing), the system file is skipped; a test that sets its own identity or
    `-c` options still wins. The file's content is constant: one per session (#2798), the test only
    sets the variables."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(_neutral_git_config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")

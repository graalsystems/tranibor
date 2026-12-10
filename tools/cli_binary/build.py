#!/usr/bin/env python3
"""Builds a Tranibor program as ONE native, self-contained file with Nuitka (S62-07, S89-26).

    python tools/cli_binary/build.py                    # the `tranibor` CLI of this machine, into dist/cli/
    python tools/cli_binary/build.py --target outpost   # `tranibor-outpost`, into dist/outpost/
    python tools/cli_binary/build.py --out some/dir     # elsewhere
    python tools/cli_binary/build.py --manylinux        # Linux: in the manylinux_2_28 image (docker)
    make cli-binary / make outpost-binary               # the latter on Linux, the former elsewhere

Two targets. `cli` is the `tranibor` command line (S62-07, ADR 0151), for five platforms. `outpost` is
`tranibor-outpost`, a person's runner (S89-26, ADR 0262): the daemon, and the runner it starts as a process
of its own in native mode (ADR 0262 §10), in one file (`outpost_entry.py` hands `runner …` to the runner and
everything else to the daemon). It is built for Linux and macOS only: on Windows the daemon's journal and the
runner's launcher are POSIX-only, and the build points to WSL2 instead.

Nuitka compiles the entry point and everything it imports to C, links it with the Python runtime, and packs
the result in one executable (`--mode=onefile`, standalone inside): the person who runs it installs no
Python, no SDK, no runtime. A build makes the binary of the machine it runs on — Nuitka does not
cross-compile — so the release builds each target on a native runner.

What goes in is exactly what the program needs, and nothing the workspace happens to have: a fresh virtual
environment receives the target's own dependencies, pinned by `uv.lock` (`uv export --package …`), then the
target's workspace packages as wheels. The CLI's `tranibor-core` comes WITHOUT its `telemetry` extra, so
OpenTelemetry is not even installed; the runner's carries it, its traces being the runner's own (ADR 0018).

Each target names modules it must never carry. The CLI never the server nor OpenTelemetry; the outpost never
the API, the orchestrator, SQLAlchemy or Temporal. Two checks hold it. Before Nuitka runs, the build walks
the import closure of the entry point in that environment the way Nuitka follows it — imports inside
functions too, those under `if TYPE_CHECKING:` not — and stops, naming the chain of imports, when it would
pull in one of them (`check_closure`). After, it reads Nuitka's compilation report and stops if one is in it
anyway (`forbidden_in`). A forbidden module that the environment does not hold, imported lazily by a function
the program never calls, cannot go in and is only listed.

The data the programs read at run time ships inside: the workflow templates, the policy presets and the
catalogues of `tranibor_core`, the JSON Schemas and the OpenAPI of `tranibor_contracts`
(`importlib.resources`), the runner's pinned agent versions, and the distribution metadata `--version`
reads.

On Linux the release builds with `--manylinux`: inside the PyPA `manylinux_2_28` image, whose
glibc is 2.28, so the binary runs on any distribution from RHEL 8, Debian 10 or Ubuntu 18.10 on; a
binary built on the runner itself would need that runner's glibc (2.39 on Ubuntu 24.04, which leaves
out RHEL 9 and Debian 12). The image brings its own Python 3.12; the script installs uv and ccache
in it and runs this same file.

Requires `uv` and a C compiler (gcc or clang; MSVC or the MinGW Nuitka downloads on Windows), or
docker with `--manylinux`. Nuitka's cache (and ccache's, inside it) lives in
`build/cli-binary/cache/` unless `NUITKA_CACHE_DIR` says otherwise: the CI keeps it between runs.
"""

from __future__ import annotations

import argparse
import ast
import collections
import dataclasses
import fnmatch
import hashlib
import importlib.machinery
import json
import os
import pathlib
import platform
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections.abc import Collection, Iterable, Iterator, Sequence

ROOT = pathlib.Path(__file__).resolve().parents[2]
HERE = pathlib.Path(__file__).resolve().parent
REQUIREMENTS = HERE / "requirements.txt"
ENTRY = HERE / "entry.py"
#: The personal bundle, as the CLI package carries it (`tranibor_cli.local.bundle`).
BUNDLE = ROOT / "packages" / "cli" / "src" / "tranibor_cli" / "local" / "bundle"
#: The publishing identity (ADR 0156), read as a file: this script runs before the workspace is installed.
PUBLISHING_JSON = ROOT / "packages" / "core" / "src" / "tranibor_core" / "publishing.json"
#: The platforms and the end of each file's name (`tranibor_core.publishing.CLI_PLATFORMS`; a test holds
#: the two in step).
PLATFORMS: dict[tuple[str, str], str] = {
    ("linux", "x86_64"): "linux-x86_64",
    ("linux", "arm64"): "linux-arm64",
    ("macos", "arm64"): "macos-arm64",
    ("macos", "x86_64"): "macos-x86_64",
    ("windows", "x86_64"): "windows-x86_64.exe",
}


#: The former name the files are also released under for the window of ADR 0226 R5 (through 0.31.x):
#: `tranibor_core.publishing.FORMER_CLI_PREFIX`, repeated here as this script runs without the workspace.
FORMER_CLI_PREFIX = "choregos"


def prefixes() -> tuple[str, str]:
    """The identity's `image_prefix`, the files' name, and their former name."""
    data = json.loads(PUBLISHING_JSON.read_text(encoding="utf-8"))
    return str(data["image_prefix"]), FORMER_CLI_PREFIX


PREFIX, FORMER_PREFIX = prefixes()
#: The stable, version-less file names (shared contract of S62-07 and S62-08): `<prefix>-<platform>`,
#: `tranibor-linux-x86_64` (ADR 0226 R5). The release also attaches each under the former prefix.
TARGETS: dict[tuple[str, str], str] = {target: f"{PREFIX}-{end}" for target, end in PLATFORMS.items()}
#: The workspace packages the CLI's binary is built from, in install order.
PACKAGES = ("packages/contracts", "packages/core", "packages/cli")
#: Modules that must never be in the CLI's binary: the CLI does not trace, and the server is not its own.
FORBIDDEN_MODULES = ("opentelemetry", "tranibor_orchestrator", "tranibor_api", "sqlalchemy", "temporalio")
#: fnmatch patterns of the `pygments.lexers` modules left out: all but `python` and `_mapping`.
PYGMENTS_LEFT_OUT = ("[a-oq-z]*", "p[a-xz]*", "py[a-su-z]*", "_[a-ln-z]*", "_m[b-z]*")
#: Distributions whose metadata the CLI's binary must carry: `tranibor --version`, the version check
#: against the instance and `tranibor self update` (S62-08) read `tranibor-cli`'s.
REQUIRED_METADATA = ("tranibor-cli",)

#: `tranibor-outpost`'s file names (S89-26): Linux and macOS, never Windows (ADR 0262 §10).
OUTPOST_TARGETS: dict[tuple[str, str], str] = {
    target: f"{PREFIX}-outpost-{end}" for target, end in PLATFORMS.items() if target[0] != "windows"
}
#: What a person's runner must never carry: it runs what placement sent it, and decides and stores nothing
#: of the platform's. Never left out with `--nofollow-import-to`: a leak fails the build instead.
OUTPOST_FORBIDDEN_MODULES = ("tranibor_api", "tranibor_orchestrator", "sqlalchemy", "temporalio")
NO_WINDOWS_OUTPOST = (
    "there is no native tranibor-outpost for Windows: the daemon's journal and the runner's launcher are "
    "POSIX-only (ADR 0262 §10). On Windows, run tranibor-outpost-linux-x86_64 inside WSL2: "
    "`tranibor local up` starts the stack there and starts no runner (the container profile needs a "
    "policy for the container's "
    "own door, which it does not write yet)."
)
OUTPOST_UNSIGNED = (
    "tranibor-outpost is not signed: no signing certificate exists until BLOCKERS S62-07 is resolved. "
    "Nuitka's ad hoc signature is all a macOS binary carries; its sha256 is what a person checks."
)

#: The image of the Linux build (`--manylinux`), by architecture: glibc 2.28, a Python 3.12 inside.
MANYLINUX = {
    "x86_64": "quay.io/pypa/manylinux_2_28_x86_64:2026.10.26-1",
    "arm64": "quay.io/pypa/manylinux_2_28_aarch64:2026.10.26-1",
}
MANYLINUX_PYTHON = "/opt/python/cp312-cp312/bin/python3.12"
CACHE = ROOT / "build" / "cli-binary" / "cache"
_OS = {"linux": "linux", "darwin": "macos", "windows": "windows"}
_ARCH = {"x86_64": "x86_64", "amd64": "x86_64", "arm64": "arm64", "aarch64": "arm64"}


@dataclasses.dataclass(frozen=True)
class Target:
    """One program the build makes: its files, what goes in it, and what must never."""

    #: The word `--target` takes; it also names the onefile cache directory.
    key: str
    #: The program's name, as a person types it.
    program: str
    #: (os, arch) -> the file's stable, version-less name.
    files: dict[tuple[str, str], str]
    #: The workspace packages the binary is built from, in install order: wheels, never editable.
    packages: tuple[str, ...]
    #: The workspace distributions whose pinned dependencies `uv export` writes.
    exported: tuple[str, ...]
    entry: pathlib.Path
    #: The modules the entry point imports: where the walk of the import closure starts.
    roots: tuple[str, ...]
    #: Modules that must never be in the binary: checked on the closure, then on Nuitka's report.
    forbidden: tuple[str, ...]
    #: Distributions refused in the pinned export already (a substring of the line).
    forbidden_distributions: tuple[str, ...]
    #: `--nofollow-import-to`: never followed, never compiled, never walked.
    left_out: tuple[str, ...]
    #: `--include-package-data`: the data files read at run time.
    package_data: tuple[str, ...]
    #: `--include-package`: what is imported by name and that no import statement names.
    included_packages: tuple[str, ...]
    #: `--include-distribution-metadata`: the binary must carry it.
    metadata: tuple[str, ...]
    #: The `pyproject.toml` whose version the binary is built at.
    version_file: pathlib.Path
    description: str
    #: Why an OS has no binary of this program, said to whoever asks for one.
    refused: dict[str, str] = dataclasses.field(default_factory=dict)
    #: Why the binary is not signed, when it is not: the build says so and passes no signing option.
    unsigned: str = ""
    #: Folders of the repository whose every file the binary carries, by the path a program reads it at:
    #: `--include-package-data` copies them, except the ones Nuitka takes for code (`.py`), named one by
    #: one with `--include-data-files`; the report is then checked for every one of them.
    data_folders: tuple[tuple[pathlib.Path, str], ...] = ()

    def with_roots(self, roots: Iterable[str]) -> Target:
        return dataclasses.replace(self, roots=tuple(roots))


CLI = Target(
    key="cli",
    program=PREFIX,
    files=TARGETS,
    packages=PACKAGES,
    exported=("tranibor-cli",),
    entry=ENTRY,
    roots=("tranibor_cli.main",),
    forbidden=FORBIDDEN_MODULES,
    forbidden_distributions=("opentelemetry",),
    left_out=(
        # Never followed even if present: the offline demo imports the orchestrator, lazily.
        "tranibor_orchestrator",
        "opentelemetry",
        # Installed to compress the onefile payload, and an optional codec of httpx: not the CLI's.
        "zstandard",
        # Pygments' 260 lexers were a third of the compiled code; Rich highlights only Python
        # (a traceback). Every lexer module but `python` and the name table `_mapping` is left out,
        # by patterns: a `--nofollow-import-to` wins over an `--include-module`.
        *(f"pygments.lexers.{pattern}" for pattern in PYGMENTS_LEFT_OUT),
    ),
    # The data `tranibor_core` and `tranibor_contracts` read at run time; the workspace (`tranibor chat`,
    # S67-09): Textual's stylesheets, its themes and its Unicode tables.
    # `tranibor_cli` itself: the personal bundle `tranibor local up` writes (`local/bundle/`, S89-28).
    package_data=(
        "tranibor_cli",
        "tranibor_core",
        "tranibor_contracts",
        "jsonschema_specifications",
        "textual",
    ),
    # Typer finds the shell for `--install-completion` by importing a module by name; Rich loads its
    # Unicode width tables by name too.
    included_packages=("shellingham", "rich._unicode_data"),
    metadata=REQUIRED_METADATA,
    version_file=ROOT / "packages" / "cli" / "pyproject.toml",
    description="Tranibor command line",
    # The personal bundle `tranibor local up` writes and `tranibor local backup` runs (S89-28, S89-30): its
    # `backup.py` is a file the CLI reads, not a module it imports. Left out as code, the 0.31.3 binary
    # failed at `local up` with `FileNotFoundError` on it (the nightly's `personal-install`, 2026-12-09).
    data_folders=((BUNDLE, "tranibor_cli/local/bundle"),),
)

OUTPOST = Target(
    key="outpost",
    program=f"{PREFIX}-outpost",
    files=OUTPOST_TARGETS,
    refused={"windows": NO_WINDOWS_OUTPOST},
    # The daemon, the runner it starts in native mode, and what they import of the workspace: the runner's
    # MCP listener is `tranibor_tools_mcp`'s.
    packages=(
        "packages/contracts",
        "packages/core",
        "packages/adapters",
        "packages/tools-mcp",
        "packages/outpost",
        "packages/runner",
    ),
    exported=("tranibor-outpost", "tranibor-runner"),
    entry=HERE / "outpost_entry.py",
    roots=("tranibor_outpost.cli", "tranibor_runner.cli"),
    forbidden=OUTPOST_FORBIDDEN_MODULES,
    forbidden_distributions=("sqlalchemy", "temporalio", "tranibor-api", "tranibor-orchestrator"),
    left_out=("zstandard", *(f"pygments.lexers.{pattern}" for pattern in PYGMENTS_LEFT_OUT)),
    # The policy's schema, the core's catalogues, the runner's pinned agent versions (`versions.lock`) and
    # the adapters' recorded fakes.
    package_data=(
        "tranibor_core",
        "tranibor_contracts",
        "jsonschema_specifications",
        "tranibor_runner",
        "tranibor_adapters",
    ),
    included_packages=("rich._unicode_data",),
    # `--version` reads `tranibor-outpost`'s; OpenTelemetry finds its context and its propagators by entry
    # point, which lives in the metadata.
    metadata=(
        "tranibor-outpost",
        "tranibor-runner",
        "tranibor-core",
        "opentelemetry-api",
        "opentelemetry-sdk",
    ),
    version_file=ROOT / "packages" / "outpost" / "pyproject.toml",
    description="Tranibor outpost daemon and runner",
    unsigned=OUTPOST_UNSIGNED,
)

BUILD_TARGETS = {CLI.key: CLI, OUTPOST.key: OUTPOST}


def host_target() -> tuple[str, str]:
    """(os, arch) of this machine, in the manifest's words (`linux|macos|windows`, `x86_64|arm64`)."""
    system, machine = platform.system().lower(), platform.machine().lower()
    if system not in _OS or machine not in _ARCH:
        raise SystemExit(f"no native CLI binary for {platform.system()} {platform.machine()}")
    return _OS[system], _ARCH[machine]


def file_name(os_name: str, arch: str, target: Target = CLI) -> str:
    if os_name in target.refused:
        raise SystemExit(target.refused[os_name])
    try:
        return target.files[(os_name, arch)]
    except KeyError:
        raise SystemExit(f"no native {target.program} binary for {os_name} {arch}") from None


def target_version(target: Target) -> str:
    """The version of the target's `pyproject.toml`, the one `tools/bump_version.py` sets."""
    text = target.version_file.read_text(encoding="utf-8")
    found = re.search(r'^version = "([^"]+)"', text, re.M)
    if not found:
        raise SystemExit(f"{target.version_file.relative_to(ROOT)} has no version")
    return found.group(1)


def cli_version() -> str:
    """The version of `packages/cli/pyproject.toml`, the one `tools/bump_version.py` sets."""
    return target_version(CLI)


def numeric_version(version: str) -> str:
    """`0.25.3-rc.1` -> `0.25.3.0`: Windows' file version takes four numbers, nothing else."""
    numbers = [int(part) for part in re.findall(r"\d+", version.split("-", 1)[0])[:3]]
    return ".".join(str(n) for n in [*numbers, 0, 0, 0, 0][:4])


def source_digest(target: Target = CLI) -> str:
    """A digest of what the binary is made of: the onefile cache directory is named after it, so a
    rebuilt binary never runs files a previous one of the same version unpacked."""
    digest = hashlib.sha256((ROOT / "uv.lock").read_bytes())
    for path in (REQUIREMENTS, target.entry, pathlib.Path(__file__).resolve()):
        digest.update(path.read_bytes())
    for package in target.packages:
        for path in sorted((ROOT / package).rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts and "tests" not in path.parts:
                digest.update(str(path.relative_to(ROOT)).encode())
                digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


def _run(command: list[str], **kwargs: object) -> None:
    print("+ " + " ".join(command), flush=True)
    subprocess.run(command, check=True, **kwargs)  # type: ignore[call-overload]  # noqa: S603


def _venv_python(venv: pathlib.Path) -> pathlib.Path:
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _uv() -> str:
    uv = shutil.which("uv")
    if uv is None:
        raise SystemExit("`uv` is not on the PATH: https://docs.astral.sh/uv/")
    return uv


def export_requirements(target: Target) -> str:
    """The target's third-party dependencies, pinned by `uv.lock`, one requirement per line."""
    packages = [word for name in target.exported for word in ("--package", name)]
    return subprocess.run(  # noqa: S603 - uv, with fixed arguments
        [
            _uv(),
            "export",
            "--frozen",
            "--no-dev",
            "--no-emit-workspace",
            *packages,
            "--no-hashes",
            "--no-header",
            "--no-annotate",
        ],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def exported_distributions(target: Target) -> list[str]:
    """The names of the distributions `export_requirements` pins."""
    names = [
        re.split(r"[\s=<>!~;\[]", line, maxsplit=1)[0] for line in export_requirements(target).splitlines()
    ]
    return sorted({name for name in names if name and not name.startswith(("#", "-"))})


def workspace_modules(target: Target) -> set[str]:
    """The top-level modules of the target's workspace packages."""
    return {
        path.name
        for package in target.packages
        for path in (ROOT / package / "src").iterdir()
        if (path / "__init__.py").is_file()
    }


def prepare_environment(work: pathlib.Path, python: str, target: Target = CLI) -> pathlib.Path:
    """A virtual environment holding the target's packages, their pinned dependencies and Nuitka;
    nothing else."""
    uv = _uv()
    venv = work / "venv"
    if venv.exists():
        shutil.rmtree(venv)
    _run([uv, "venv", "--python", python, str(venv)])
    pinned = work / f"requirements-{target.key}.txt"
    pinned.write_text(export_requirements(target), encoding="utf-8")
    leaked = [
        line
        for line in pinned.read_text(encoding="utf-8").splitlines()
        if any(name in line.lower() for name in target.forbidden_distributions)
    ]
    if leaked:
        raise SystemExit(f"the dependencies of {target.program} carry what it must not: {leaked}")
    python_path = str(_venv_python(venv))
    _run([uv, "pip", "install", "--python", python_path, "-r", str(pinned), "-r", str(REQUIREMENTS)])
    # Wheels, not editable installs: the binary must be built from what a release ships.
    _run(
        [
            uv,
            "pip",
            "install",
            "--python",
            python_path,
            "--no-deps",
            *[str(ROOT / p) for p in target.packages],
        ]
    )
    return _venv_python(venv)


def environment_path(python: pathlib.Path) -> list[str]:
    """The import path of the environment's interpreter, as it starts (its `.pth` files read)."""
    found = subprocess.run(  # noqa: S603 - the build's own interpreter
        [str(python), "-c", "import json, sys; print(json.dumps(sys.path))"],
        check=True,
        capture_output=True,
        text=True,
    )
    return [str(entry) for entry in json.loads(found.stdout)]


# ───────────────────────────── the import closure ─────────────────────────────


def is_left_out(name: str, patterns: Iterable[str]) -> bool:
    """Whether a module is under a `--nofollow-import-to`: the module, its submodules, or a pattern."""
    return any(name == p or name.startswith(p + ".") or fnmatch.fnmatchcase(name, p) for p in patterns)


def _under(name: str, modules: Iterable[str]) -> bool:
    return any(name == m or name.startswith(m + ".") for m in modules)


@dataclasses.dataclass(frozen=True)
class _Found:
    #: The file to read: a package's `__init__.py` or a module's source; None for a namespace package or
    #: a compiled extension, which are not read.
    source: pathlib.Path | None
    #: Where its submodules are, for a package.
    locations: tuple[pathlib.Path, ...] | None


def _locate(part: str, directories: Iterable[pathlib.Path]) -> _Found | None:
    """`part` in `directories`, as Python's path finder looks: a package, a module, an extension; the
    portions of a namespace package when nothing else is found."""
    portions: list[pathlib.Path] = []
    for directory in directories:
        base = directory / part
        if (base / "__init__.py").is_file():
            return _Found(base / "__init__.py", (base,))
        if (directory / f"{part}.py").is_file():
            return _Found(directory / f"{part}.py", None)
        if any(
            (directory / f"{part}{suffix}").is_file() for suffix in importlib.machinery.EXTENSION_SUFFIXES
        ):
            return _Found(None, None)
        if base.is_dir():
            portions.append(base)
    return _Found(None, tuple(portions)) if portions else None


def _type_checking(node: ast.If) -> bool:
    test = node.test
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
        isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
    )


def _imported(tree: ast.AST, module: str, is_package: bool) -> Iterator[tuple[str, bool]]:
    """Every module name `tree` imports, anywhere in it, with whether it may be a name rather than a
    module (`from a import b`: `a.b` is tried as a module). Under `if TYPE_CHECKING:`, nothing."""
    package = module if is_package else module.rpartition(".")[0]
    pending: list[ast.AST] = [tree]
    while pending:
        node = pending.pop()
        if isinstance(node, ast.If) and _type_checking(node):
            pending.extend(node.orelse)
            continue
        if isinstance(node, ast.Import):
            yield from ((alias.name, False) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                parts = package.split(".")[: len(package.split(".")) - (node.level - 1)]
                base = ".".join([*parts, node.module] if node.module else parts)
            else:
                base = node.module or ""
            if base:
                yield base, False
                yield from ((f"{base}.{alias.name}", True) for alias in node.names if alias.name != "*")
        elif (
            isinstance(node, ast.Call)
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
            and not node.keywords
            and (
                (isinstance(node.func, ast.Attribute) and node.func.attr == "import_module")
                or (isinstance(node.func, ast.Name) and node.func.id in {"import_module", "__import__"})
            )
            and not node.args[0].value.startswith(".")
        ):
            # A module named by a constant, as Nuitka follows it.
            yield node.args[0].value, False
        pending.extend(ast.iter_child_nodes(node))


@dataclasses.dataclass
class Closure:
    """What a walk of the imports found: each module with the module that first imported it (None for a
    root), and each name imported that the environment does not hold, with who imported it."""

    modules: dict[str, str | None]
    missing: dict[str, str]

    def chain(self, name: str) -> list[str]:
        chain, via = [name], self.modules.get(name)
        while via is not None and via not in chain:
            chain.append(via)
            via = self.modules.get(via)
        return chain

    def forbidden(self, names: Iterable[str]) -> list[str]:
        """Each forbidden module the closure holds, where it enters it, with the chain that pulls it in."""
        names = tuple(names)
        entered = [
            module
            for module, via in self.modules.items()
            if _under(module, names) and not (via is not None and _under(via, names))
        ]
        return [" <- ".join(self.chain(module)) for module in sorted(entered)]


def import_closure(
    roots: Iterable[str],
    search_path: Sequence[str],
    *,
    left_out: Collection[str] = (),
    only: Collection[str] | None = None,
    stop_at: Collection[str] = (),
) -> Closure:
    """The modules `roots` import, transitively, in the environment whose import path is `search_path`: the
    imports Nuitka follows, inside functions too; not those under `if TYPE_CHECKING:` nor those matched by a
    `left_out` pattern, nor the standard library. `only` limits the top-level modules the environment holds.
    A module under `stop_at` (a forbidden one) is recorded where it is met, and not walked into."""
    directories = [pathlib.Path(entry or ".") for entry in search_path]
    standard = set(sys.stdlib_module_names)
    found: dict[str, _Found | None] = {}

    def locate(name: str) -> _Found | None:
        if name not in found:
            parent, _, part = name.rpartition(".")
            if not parent:
                held = only is None or name in only
                found[name] = _locate(name, directories) if held else None
            else:
                outer = locate(parent)
                found[name] = _locate(part, outer.locations) if outer and outer.locations else None
        return found[name]

    modules: dict[str, str | None] = {}
    missing: dict[str, str] = {}
    queue: collections.deque[tuple[str, str | None, bool]] = collections.deque(
        (root, None, False) for root in roots
    )
    patterns = tuple(left_out)
    while queue:
        name, via, maybe_a_name = queue.popleft()
        if name in modules or name.split(".")[0] in standard or is_left_out(name, patterns):
            continue
        where = locate(name)
        if where is None:
            if not maybe_a_name and via is not None:
                missing.setdefault(name, via)
            continue
        modules[name] = via
        parent = name.rpartition(".")[0]
        if parent:
            # Importing a submodule imports its package first, for the same importer.
            queue.append((parent, via, False))
        if where.source is None or _under(name, stop_at):
            continue
        try:
            tree = ast.parse(where.source.read_bytes(), filename=str(where.source))
        except (SyntaxError, ValueError):
            continue
        for imported, may_be_a_name in _imported(tree, name, where.locations is not None):
            queue.append((imported, name, may_be_a_name))
    return Closure(modules, missing)


def check_closure(
    target: Target, search_path: Sequence[str], *, only: Collection[str] | None = None
) -> Closure:
    """The target's import closure in that environment; stops the build when it holds a forbidden module, or
    when the entry point's own modules are not there (a walk that found nothing would prove nothing)."""
    closure = import_closure(
        target.roots, search_path, left_out=target.left_out, only=only, stop_at=target.forbidden
    )
    absent = [root for root in target.roots if root not in closure.modules]
    if absent:
        raise SystemExit(f"the environment of {target.program} does not hold {', '.join(absent)}")
    leaked = closure.forbidden(target.forbidden)
    if leaked:
        raise SystemExit(
            f"{target.program} would pull in modules it must not carry ({', '.join(target.forbidden)}):\n  "
            + "\n  ".join(leaked)
        )
    return closure


def nuitka_command(
    python: pathlib.Path, work: pathlib.Path, name: str, version: str, target: Target = CLI
) -> list[str]:
    numeric = numeric_version(version)
    command = [
        str(python),
        "-m",
        "nuitka",
        "--mode=onefile",
        f"--output-dir={work / 'nuitka'}",
        f"--output-filename={name}",
        f"--report={work / 'report.xml'}",
        "--assume-yes-for-downloads",
        *(f"--include-package-data={package}" for package in target.package_data),
        *data_file_options(target),
        *(f"--include-distribution-metadata={distribution}" for distribution in target.metadata),
        *(f"--include-package={package}" for package in target.included_packages),
        *(f"--nofollow-import-to={pattern}" for pattern in target.left_out),
        # Unpacked once per build into the user's cache, then reused: a cold start pays the
        # extraction once, every later call starts from the unpacked files.
        f"--onefile-tempdir-spec={{CACHE_DIR}}/{PREFIX}/{target.key}-{version}-{source_digest(target)}",
        "--company-name=GRAAL.SYSTEMS SAS",
        f"--product-name={target.program}",
        f"--file-description={target.description}",
        f"--product-version={numeric}",
        f"--file-version={numeric}",
        "--copyright=Apache-2.0",
        "--lto=no",
    ]
    command += signing_options(target)
    command.append(str(target.entry))
    return command


def signing_options(target: Target) -> list[str]:
    """Nuitka's signing options for this target on this machine: none when the target is unsigned."""
    if target.unsigned:
        return []
    identity = os.environ.get("TRANIBOR_MACOS_SIGN_IDENTITY")
    if sys.platform == "darwin" and identity:
        # Nuitka signs the onefile bootstrap and its payload itself; a `codesign` afterwards would
        # sign a file whose appended payload it does not know about.
        return [f"--macos-sign-identity={identity}", "--macos-sign-notarization"]
    return []


#: What Nuitka leaves out of `--include-package-data` as code (`IncludedDataFiles.default_ignored_suffixes`).
CODE_SUFFIXES = (
    ".py",
    ".pyw",
    ".pyc",
    ".pyo",
    ".pyi",
    ".so",
    ".pyd",
    ".pyx",
    ".dll",
    ".dylib",
    ".exe",
    ".bin",
)


def data_files(target: Target) -> list[tuple[pathlib.Path, str]]:
    """Every file of the target's data folders, with the path the binary carries it at; caches left out."""
    return sorted(
        (path, f"{destination}/{path.relative_to(folder).as_posix()}")
        for folder, destination in target.data_folders
        for path in folder.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc"
    )


def data_file_options(target: Target) -> list[str]:
    """`--include-data-files` for the data files Nuitka would take for code and leave out."""
    return [
        f"--include-data-files={path}={destination}"
        for path, destination in data_files(target)
        if path.name.lower().endswith(CODE_SUFFIXES)
    ]


def bundled_data(report: pathlib.Path) -> list[str]:
    """The data files Nuitka's report says it put in the binary, by the path the program reads them at.

    A Windows build's report writes them with backslashes (`tranibor_cli\\local\\bundle\\Caddyfile`): they are
    read with forward slashes, as `data_files` names them, or the 0.31.6 Windows build stops on five files it
    carries."""
    tree = ET.parse(report)  # noqa: S314 - our own build's report
    return sorted(
        {node.attrib["name"].replace("\\", "/") for node in tree.iter("data_file") if "name" in node.attrib}
    )


def lacking_data(target: Target, report: pathlib.Path) -> list[str]:
    """The files of the target's data folders the report does not list: a binary that would fail on them."""
    return sorted({destination for _, destination in data_files(target)} - set(bundled_data(report)))


def bundled_modules(report: pathlib.Path) -> list[str]:
    """The module names Nuitka's compilation report says it put in the binary."""
    tree = ET.parse(report)  # noqa: S314 - our own build's report
    return sorted({node.attrib["name"] for node in tree.iter("module") if "name" in node.attrib})


def bundled_metadata(report: pathlib.Path) -> list[str]:
    """The distributions whose metadata Nuitka's report says it put in the binary."""
    tree = ET.parse(report)  # noqa: S314 - our own build's report
    return sorted({node.attrib["name"] for node in tree.iter("included_metadata") if "name" in node.attrib})


def forbidden_in(modules: list[str], forbidden: Sequence[str] = FORBIDDEN_MODULES) -> list[str]:
    return [m for m in modules if _under(m, forbidden)]


def build(out: pathlib.Path, python: str, target: Target = CLI) -> pathlib.Path:
    os_name, arch = host_target()
    name = file_name(os_name, arch, target)
    version = target_version(target)
    work = ROOT / "build" / "cli-binary" / name
    work.mkdir(parents=True, exist_ok=True)
    interpreter = prepare_environment(work, python, target)
    closure = check_closure(target, environment_path(interpreter))
    absent = sorted(m for m in closure.missing if _under(m, target.forbidden))
    print(
        f"the import closure of {target.program}: {len(closure.modules)} modules, none of "
        f"{', '.join(target.forbidden)}"
        + (
            f"; imported lazily but not installed, so never compiled in: {', '.join(absent)}"
            if absent
            else ""
        )
    )
    if target.unsigned:
        print(target.unsigned)
    # The environment's own tools first on the PATH: `patchelf` comes from its wheel.
    env = {**os.environ, "PATH": os.pathsep.join([str(interpreter.parent), os.environ.get("PATH", "")])}
    env.setdefault("NUITKA_CACHE_DIR", str(CACHE / "nuitka"))
    _run(nuitka_command(interpreter, work, name, version, target), cwd=work, env=env)
    modules = bundled_modules(work / "report.xml")
    leaked = forbidden_in(modules, target.forbidden)
    if leaked:
        raise SystemExit(f"modules {target.program} must not carry are in the binary: {leaked}")
    missing = sorted(set(target.metadata) - set(bundled_metadata(work / "report.xml")))
    if missing:
        raise SystemExit(f"the binary lacks the distribution metadata of {missing}")
    absent_data = lacking_data(target, work / "report.xml")
    if absent_data:
        raise SystemExit(f"the binary lacks the data files {absent_data}")
    out.mkdir(parents=True, exist_ok=True)
    built = out / name
    shutil.copy2(work / "nuitka" / name, built)
    size = built.stat().st_size
    print(f"built {built} ({size / 1_000_000:.1f} MB, {len(modules)} modules, version {version})")
    return built


def container_command(out: pathlib.Path, image: str, target: Target = CLI) -> list[str]:
    """`docker run` of `in_container.sh` in `image`, the repository and `out` mounted at their paths."""
    docker = shutil.which("docker")
    if docker is None:
        raise SystemExit("--manylinux needs docker")
    out.mkdir(parents=True, exist_ok=True)
    ids = (os.getuid(), os.getgid()) if hasattr(os, "getuid") else (0, 0)
    mounts = [f"--volume={ROOT}:{ROOT}"]
    if not out.is_relative_to(ROOT):
        mounts.append(f"--volume={out}:{out}")
    return [
        docker,
        "run",
        "--rm",
        *mounts,
        f"--workdir={ROOT}",
        f"--env=HOST_UID={ids[0]}",
        f"--env=HOST_GID={ids[1]}",
        f"--env=OUT={out}",
        f"--env=TARGET={target.key}",
        f"--env=PYTHON={MANYLINUX_PYTHON}",
        f"--env=NUITKA_CACHE_DIR={os.environ.get('NUITKA_CACHE_DIR', CACHE / 'nuitka')}",
        f"--env=UV_CACHE_DIR={CACHE / 'uv'}",
        image,
        "bash",
        str(HERE / "in_container.sh"),
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument(
        "--target", choices=sorted(BUILD_TARGETS), default=CLI.key, help="the program to build"
    )
    parser.add_argument("--out", type=pathlib.Path, help="where the binary goes (dist/<target>/)")
    parser.add_argument("--python", default="3.12", help="the interpreter uv builds with")
    parser.add_argument(
        "--manylinux", action="store_true", help="Linux: build in the manylinux_2_28 image (glibc 2.28)"
    )
    parser.add_argument("--container", help="Linux: build in this image instead (it must have PYTHON)")
    args = parser.parse_args()
    target = BUILD_TARGETS[args.target]
    out = (args.out or ROOT / "dist" / target.key).resolve()
    os_name, arch = host_target()
    file_name(os_name, arch, target)  # a platform the target refuses says why, before anything is made
    try:
        if args.manylinux or args.container:
            if os_name != "linux":
                raise SystemExit("--manylinux and --container build Linux binaries, on Linux")
            _run(container_command(out, args.container or MANYLINUX[arch], target))
            return 0
        build(out, args.python, target)
    except subprocess.CalledProcessError as exc:
        print(f"build failed: `{exc.cmd[0]}` exited with {exc.returncode}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

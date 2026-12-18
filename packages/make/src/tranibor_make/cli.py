# SPDX-License-Identifier: Apache-2.0
"""`tranibor-make`: the job step of Ask's `make` task (ADR 0309 §5, ADR 0056's contract with a command).

It reads what the runner laid in the job's workspace:

- `.tranibor/fields.json`: the work item's fields, `question` (the person's request) and `script` (the
  Python the assistant wrote and the person confirmed);
- `.tranibor/inputs/`: the files handed to the work item, the discussion's files, under their names.

It runs the script in a directory of its own, `.tranibor/make/`, where `inputs/` holds a copy of every input
and `out/` is empty, with `python -I` (no user site, no `PYTHON*` variable), an environment that names no
token and no address of the platform, and a time limit. The pod reaches no host (its network is empty), so
neither can the script. Then it keeps what the script wrote in `out/` (a page, Office files, a table or a
PDF, at most `MAX_MADE`, each within its size), copies it to `.tranibor/outputs/` for the runner to store,
and writes `.tranibor/job.json`:

    {"summary": "...", "facts": {...}, "outputs": {"made": {"status": "made", "files": [...],
     "inputs": [...], "script_digest": "sha256:...", "exit_code": 0, "error": null, "refused": []}}}

A recipe that names `tools` (ADR 0334 §2) calls them through the tool bridge the runner serves the job on a
Unix socket: the runner gives this command the socket's path (`TRANIBOR_TOOLS_SOCKET`) and writes the
generated client in `.tranibor/tools/`. This command copies the client to `.tranibor/make/tools/`, passes
the script that path and the socket's, and nothing else of the runner (no token, no address), and runs the
script through a bootstrap (`python -I -c BOOTSTRAP recipe.py`) that puts the client's directory first on
`sys.path`, since `-I` reads no `PYTHONPATH`, then runs the script as `__main__`. A recipe that names tools
without a bridge is a make that says so, its script not run. A script without tools runs exactly as before.
Its exit code is 0 once that document is written, whatever the script did: a script that fails, or writes
nothing, is a make that says so (`status: failed`, the tail of its output in `error`), and the discussion is
told. It is 2 when the job's own input is not there (no fields, no script), with a document that says so.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Final

RUN_DIR: Final = ".tranibor"
WORK: Final = "make"
SCRIPT: Final = "recipe.py"
#: The bridge's socket, as the runner names it to this command (`tranibor_core.make.TOOLS_SOCKET_VARIABLE`).
TOOLS_SOCKET_VARIABLE: Final = "TRANIBOR_TOOLS_SOCKET"
#: The client's directory, as the script's environment names it (`tool_client.DIRECTORY_VARIABLE`).
TOOLS_DIR_VARIABLE: Final = "TRANIBOR_TOOLS_DIR"
#: Where the runner writes the generated client in the run directory (`tranibor_core.make.TOOLS_CLIENT_DIR`),
#: and where this command copies it beside the script.
TOOLS: Final = "tools"
#: What runs a recipe's script that names tools: `-I` ignores `PYTHONPATH` and does not put the script's
#: directory on `sys.path`, so the client's directory is put there, then the script runs as `__main__` (its
#: `__file__` the script's, which the client digests and sends with each call).
BOOTSTRAP: Final = (
    "import os, runpy, sys\n"
    f"sys.path.insert(0, os.environ[{TOOLS_DIR_VARIABLE!r}])\n"
    "script = sys.argv[1]\n"
    "sys.argv = sys.argv[1:]\n"
    "runpy.run_path(script, run_name='__main__')\n"
)
#: The output the job declares (`tranibor_core.make.MADE`).
MADE: Final = "made"
#: The types a made file may have, by extension, and the most one make keeps (`tranibor_core.make`).
MADE_TYPES: Final = {
    ".html": "html",
    ".htm": "html",
    ".pptx": "pptx",
    ".docx": "docx",
    ".xlsx": "xlsx",
    ".csv": "csv",
    ".pdf": "pdf",
}
MAX_MADE: Final = 10
MAX_MADE_BYTES: Final = 10 * 1024 * 1024
MAX_PAGE_BYTES: Final = 2 * 1024 * 1024
ERROR_CHARS: Final = 2_000
#: The exit code a make reports for a script it did not run (a recipe with tools and no bridge).
NOT_RUN: Final = 126
#: The job step's own limit is ten minutes (`max_minutes`): the script stops before it.
DEFAULT_TIMEOUT_S: Final = 540
#: An artifact's name (`tranibor_contracts.ARTIFACT_NAME_PATTERN`), and the names the platform keeps.
_NAME: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
RESERVED: Final = frozenset({"diff", "attachments", MADE})


class InputError(ValueError):
    """The job's workspace does not hold what a make runs on."""


def digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _regular(folder: Path) -> list[Path]:
    """The regular files directly in `folder`, by name: no link, no sub-folder."""
    if not folder.is_dir() or folder.is_symlink():
        return []
    return sorted((p for p in folder.iterdir() if p.is_file() and not p.is_symlink()), key=lambda p: p.name)


def _fields(run: Path) -> tuple[str, str, bool]:
    path = run / "fields.json"
    if not path.is_file():
        raise InputError(f"`{RUN_DIR}/fields.json` is missing: the runner writes the work item's fields")
    try:
        fields = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise InputError(f"`{RUN_DIR}/fields.json` is unreadable: {exc}") from exc
    if not isinstance(fields, dict):
        raise InputError(f"`{RUN_DIR}/fields.json` is not an object")
    script, question = fields.get("script"), fields.get("question")
    if not isinstance(script, str) or not script.strip():
        raise InputError("the make has no `script` to run")
    return (question if isinstance(question, str) else ""), script, bool(fields.get("tools"))


def _environment(work: Path, socket: str | None = None) -> dict[str, str]:
    """What the script runs with: no variable of the runner, so no run token, no address of the platform. A
    recipe with tools gets two paths more: the bridge's socket and the client's directory."""
    tools = {TOOLS_SOCKET_VARIABLE: socket, TOOLS_DIR_VARIABLE: str(work / TOOLS)} if socket else {}
    return {
        **tools,
        "PATH": "/opt/make/bin:/usr/local/bin:/usr/bin:/bin",
        "HOME": str(work / "tmp"),
        "TMPDIR": str(work / "tmp"),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUNBUFFERED": "1",
        "MPLBACKEND": "Agg",
    }


def _kept(out: Path, refused: list[str]) -> list[tuple[Path, str]]:
    """The files of `out/` a make delivers, with their type; the others are refused with why."""
    kept: list[tuple[Path, str]] = []
    for path in _regular(out):
        type_ = MADE_TYPES.get(path.suffix.lower())
        size = path.stat().st_size
        if type_ is None:
            refused.append(f"{path.name}: a make writes {', '.join(sorted(set(MADE_TYPES.values())))}")
        elif not _NAME.fullmatch(path.name) or path.stem.lower() in RESERVED:
            refused.append(f"{path.name}: not a name an artifact may have (letters, digits, `.`, `_`, `-`)")
        elif size == 0:
            refused.append(f"{path.name}: empty")
        elif size > (MAX_PAGE_BYTES if type_ == "html" else MAX_MADE_BYTES):
            limit = (MAX_PAGE_BYTES if type_ == "html" else MAX_MADE_BYTES) // (1024 * 1024)
            refused.append(f"{path.name}: more than {limit} MiB")
        elif len(kept) >= MAX_MADE:
            refused.append(f"{path.name}: a make delivers {MAX_MADE} files at most")
        else:
            kept.append((path, type_))
    for path in sorted(out.iterdir() if out.is_dir() else [], key=lambda p: p.name):
        if path.is_symlink() or not path.is_file():
            refused.append(f"{path.name}: not a regular file")
    return kept


def _tail(text: str) -> str:
    return text.strip()[-ERROR_CHARS:]


def _client(run: Path, work: Path, socket: str | None) -> str | None:
    """Copies the generated client beside the script; why a recipe with tools cannot run, or `None`."""
    written = run / TOOLS
    if not socket:
        return "the recipe names tools, but the job was served no tool bridge: its script was not run"
    if not written.is_dir() or written.is_symlink() or not any(written.iterdir()):
        return "the recipe names tools, but the runner wrote no client for them: its script was not run"
    shutil.copytree(written, work / TOOLS, symlinks=False)
    return None


def make(workspace: Path, *, python: str, timeout_s: int, socket: str | None = None) -> dict[str, Any]:
    """Runs the script of the workspace's fields on its inputs; returns the job's document, written too.
    `socket` is the tool bridge's, for a recipe that names tools."""
    run = workspace / RUN_DIR
    question, script, with_tools = _fields(run)
    work = run / WORK
    if work.exists():
        shutil.rmtree(work)
    for folder in ("inputs", "out", "tmp"):
        (work / folder).mkdir(parents=True)
    inputs: list[dict[str, Any]] = []
    for path in _regular(run / "inputs"):
        data = path.read_bytes()
        (work / "inputs" / path.name).write_bytes(data)
        inputs.append({"name": path.name, "digest": digest(data), "size": len(data)})
    (work / SCRIPT).write_text(script, encoding="utf-8")
    error: str | None = _client(run, work, socket) if with_tools else None
    argv = [python, "-I", "-c", BOOTSTRAP, SCRIPT] if with_tools else [python, "-I", SCRIPT]
    if error is not None:
        exit_code = NOT_RUN
    else:
        try:
            done = subprocess.run(  # noqa: S603 - argv, never a shell line; the script is the person's confirmed one
                argv,
                cwd=work,
                env=_environment(work, socket if with_tools else None),
                capture_output=True,
                text=True,
                timeout=timeout_s,
                check=False,
            )
            exit_code = done.returncode
            if exit_code != 0:
                error = _tail(done.stderr or done.stdout) or f"the script exited with {exit_code}"
        except subprocess.TimeoutExpired:
            exit_code = 124
            error = f"the script ran for more than {timeout_s} seconds and was stopped"
    refused: list[str] = []
    kept = _kept(work / "out", refused)
    files: list[dict[str, Any]] = []
    outputs = run / "outputs"
    outputs.mkdir(parents=True, exist_ok=True)
    for path, type_ in kept if exit_code == 0 else []:
        data = path.read_bytes()
        (outputs / path.name).write_bytes(data)
        files.append({"name": path.name, "type": type_, "digest": digest(data), "size": len(data)})
    if exit_code == 0 and not files:
        error = "the script wrote nothing a make delivers in `out/`" + (
            f" ({'; '.join(refused)})" if refused else ""
        )
    if error and inputs:
        error = f"{error}\n(inputs/: {', '.join(i['name'] for i in inputs)})"
    made = {
        "status": "made" if files else "failed",
        "files": files,
        "inputs": inputs,
        "question": question[:2000],
        "script_digest": digest(script.encode("utf-8")),
        "exit_code": exit_code,
        "error": error,
        "refused": refused[:20],
    }
    summary = (
        f"made {len(files)} file(s): {', '.join(f['name'] for f in files)}"
        if files
        else "made nothing: " + (error or "no file")[:300]
    )
    document = {
        "summary": summary,
        "facts": {"made_files": len(files), "script_exit": exit_code, "inputs_read": len(inputs)},
        "outputs": {MADE: made},
    }
    (run / "job.json").write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return document


def main(argv: list[str] | None = None) -> int:
    summary = __doc__.splitlines()[0] if __doc__ else ""
    parser = argparse.ArgumentParser(prog="tranibor-make", description=summary)
    parser.add_argument("--workspace", type=Path, default=None, help="the job's workspace")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT_S, help="seconds the script may run")
    parser.add_argument("--python", default=sys.executable, help="the interpreter the script runs with")
    args = parser.parse_args(argv)
    workspace = args.workspace or Path(os.environ.get("TRANIBOR_WORKSPACE") or Path.cwd())
    try:
        made = make(
            workspace,
            python=args.python,
            timeout_s=max(1, args.timeout),
            socket=os.environ.get(TOOLS_SOCKET_VARIABLE) or None,
        )
    except InputError as refusal:
        run = workspace / RUN_DIR
        run.mkdir(parents=True, exist_ok=True)
        (run / "job.json").write_text(json.dumps({"summary": str(refusal)[:300]}) + "\n", encoding="utf-8")
        print(f"tranibor-make: {refusal}", file=sys.stderr)
        return 2
    print(made["summary"])
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())

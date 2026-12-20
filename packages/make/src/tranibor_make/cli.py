# SPDX-License-Identifier: Apache-2.0
"""`tranibor-make`: the job step of Ask's `make` task (ADR 0309 §5, ADR 0056's contract with a command).

It reads what the runner laid in the job's workspace:

- `.tranibor/fields.json`: the work item's fields, `question` (the person's request) and `script` (the
  Python the assistant wrote and the person confirmed), and for a recipe with a form (ADR 0334 §5)
  `parameters` (what it declares) and `params` (its owner's values);
- `.tranibor/inputs/`: the files handed to the work item, the discussion's files, under their names.

It runs the script in a directory of its own, `.tranibor/make/`, where `inputs/` holds a copy of every input,
`params.json` the values of its parameters when it declares any (checked against them first: values that do
not fit are a make that failed and says which, the script never run), and `out/` is empty, with `python -I`
(no user site, no `PYTHON*` variable), an environment that names no token and no address of the platform, and
a time limit. The pod reaches no host (its network is empty), so
neither can the script. Then it keeps what the script wrote in `out/` (a page, Office files, a table or a
PDF, at most `MAX_MADE`, each within its size), copies it to `.tranibor/outputs/` for the runner to store,
and writes `.tranibor/job.json`:

    {"summary": "...", "facts": {...}, "outputs": {"made": {"status": "made", "files": [...],
     "inputs": [...], "script_digest": "sha256:...", "exit_code": 0, "error": null, "refused": [],
     "printed": "...", "figures": {...}, "figures_refused": null}}}

A run keeps its trace (ADR 0341 §1, S102-16): `printed` is the tail of what the script printed on its standard
output, whether it succeeded or failed (`PRINTED_CHARS`), and `figures` what it wrote in `out/figures.json`,
one entry per figure its document shows, `{"<name>": {"value": ..., "unit": "...", "from": [...]}}`. That
file is not a file the make delivers: a file that is not that shape is refused with a sentence in
`figures_refused`, and the make is not failed for it. Its rules and bounds are `tranibor_core.recipe_trace`'s,
written again here since this program imports nothing of the workspace (its tests hold the two to agree).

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
import math
import os
import re
import shutil
import subprocess
import sys
from datetime import date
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
#: The tail of the script's standard output a make keeps, whether it succeeded or failed
#: (`tranibor_core.recipe_trace.PRINTED_CHARS`).
PRINTED_CHARS: Final = 2_000
#: The file of `out/` a script writes its figures in, and its bounds (`tranibor_core.recipe_trace`).
FIGURES: Final = "figures.json"
MAX_FIGURES_BYTES: Final = 64 * 1024
MAX_FIGURES: Final = 100
MAX_FIGURE_NAME: Final = 128
MAX_FIGURE_TEXT: Final = 200
MAX_UNIT: Final = 32
MAX_FROM: Final = 20
MAX_FROM_TEXT: Final = 300
_CONTROL: Final = re.compile(r"[\x00-\x1f\x7f]")
#: The exit code a make reports for a script it did not run (a recipe with tools and no bridge).
NOT_RUN: Final = 126
#: The job step's own limit is ten minutes (`max_minutes`): the script stops before it.
DEFAULT_TIMEOUT_S: Final = 540
#: Where the script reads its parameters' values, and their bounds (`tranibor_core.recipe_parameters`).
PARAMS_FILE: Final = "params.json"
MAX_PARAMETERS: Final = 20
MAX_COLUMNS: Final = 8
MAX_ROWS: Final = 200
MAX_LIST_ITEMS: Final = 200
_DATE: Final = re.compile(r"^\d{4}-\d{2}-\d{2}$")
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


def _fields(run: Path) -> tuple[str, str, dict[str, Any]]:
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
    return (question if isinstance(question, str) else ""), script, fields


def _scalar_problem(spec: dict[str, Any], value: Any) -> str | None:
    """Why `value` is not a value of the scalar `spec` declares; the platform said the same before the run
    (`tranibor_core.artifact_records.value_problem`): this is the job's own check of what it was handed."""
    if "enum" in spec:
        return None if isinstance(value, str) and value in spec["enum"] else "is one of its choices"
    kind = spec.get("type")
    if kind == "string":
        if not isinstance(value, str):
            return "is a text"
        if spec.get("format") == "date":
            return None if _a_date(value) else "is a date, written YYYY-MM-DD"
        most = spec.get("maxLength")
        return f"is at most {most} characters" if isinstance(most, int) and len(value) > most else None
    if kind == "boolean":
        return None if isinstance(value, bool) else "is true or false"
    if kind in ("number", "integer"):
        if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
            return "is a number"
        if kind == "integer" and not (isinstance(value, int) or value.is_integer()):
            return "is a whole number"
        low, high = spec.get("minimum"), spec.get("maximum")
        if low is not None and value < low:
            return f"is at least {low}"
        if high is not None and value > high:
            return f"is at most {high}"
        return None
    return "is not of a type a recipe's parameter has"


def _a_date(value: str) -> bool:
    if not _DATE.fullmatch(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _object_problem(properties: dict[str, Any], required: list[Any], value: Any, what: str) -> str | None:
    if not isinstance(value, dict):
        return f"{what} is a JSON object"
    for key in value:
        if key not in properties:
            return f"`{key}` is not declared"
    for name, spec in properties.items():
        if name not in value:
            if name in required:
                return f"`{name}` is required"
            continue
        said = (
            _value_problem(spec, value[name]) if isinstance(spec, dict) else "is not declared as a value is"
        )
        if said:
            return f"`{name}`{said if said.startswith(',') else ' ' + said}"
    return None


def _value_problem(spec: dict[str, Any], value: Any) -> str | None:
    if spec.get("type") != "array":
        return _scalar_problem(spec, value)
    found = spec.get("items")
    items: dict[str, Any] = found if isinstance(found, dict) else {}
    table = items.get("type") == "object"
    ceiling = MAX_ROWS if table else MAX_LIST_ITEMS
    most = spec.get("maxItems", ceiling)
    most = min(most, ceiling) if isinstance(most, int) else ceiling
    if not isinstance(value, list):
        return "is a table: a list of rows" if table else "is a list"
    if len(value) > most:
        return f"holds {len(value)} {'rows' if table else 'values'}, and at most {most}"
    columns = items.get("properties") if table else None
    if table and (not isinstance(columns, dict) or len(columns) > MAX_COLUMNS):
        return f"is a table of at most {MAX_COLUMNS} columns"
    for position, each in enumerate(value, start=1):
        if isinstance(columns, dict):
            said = _object_problem(columns, list(items.get("required") or []), each, "a row")
            if said:
                return f", row {position}: {said}"
        elif (said := _scalar_problem(items, each)) is not None:
            return f", value {position}, {said}"
    return None


def params_problem(parameters: Any, values: Any) -> str | None:
    """Why the work item's `params` are not values of its `parameters`, or `None` when they are: the job's own
    check, which says what `tranibor_core.recipe_parameters.params_problem` said when the run was started."""
    if parameters is None:
        return "values are given, and the recipe declares no parameters" if values else None
    properties = parameters.get("properties") if isinstance(parameters, dict) else None
    if not isinstance(properties, dict) or not 1 <= len(properties) <= MAX_PARAMETERS:
        return f"the recipe declares from 1 to {MAX_PARAMETERS} parameters in an object's `properties`"
    required = list(parameters.get("required") or [])
    return _object_problem(properties, required, {} if values is None else values, "the values")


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
        if path.name == FIGURES:
            continue  # the run's figures (ADR 0341 §1): read apart, never a file the make delivers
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
        if path.name != FIGURES and (path.is_symlink() or not path.is_file()):
            refused.append(f"{path.name}: not a regular file")
    return kept


def _figure_problem(figure: Any) -> str | None:
    if not isinstance(figure, dict):
        return 'is an object: {"value": ..., "unit": "...", "from": [...]}'
    extra = sorted(set(figure) - {"value", "unit", "from"})
    if extra:
        return f"has `{extra[0]}`, and a figure has only `value`, `unit` and `from`"
    if "value" not in figure:
        return "has no `value`"
    value = figure["value"]
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return "has a `value` that is neither a number nor a text"
    if isinstance(value, float) and not math.isfinite(value):
        return "has a `value` that is not a finite number"
    if isinstance(value, str) and len(value) > MAX_FIGURE_TEXT:
        return f"has a text `value` of more than {MAX_FIGURE_TEXT} characters"
    unit = figure.get("unit")
    if unit is not None and (not isinstance(unit, str) or len(unit) > MAX_UNIT):
        return f"has a `unit` that is not a text of at most {MAX_UNIT} characters"
    sources = figure.get("from")
    if sources is None:
        return None
    if not isinstance(sources, list) or len(sources) > MAX_FROM:
        return f"has a `from` that is not a list of at most {MAX_FROM} inputs"
    for source in sources:
        if isinstance(source, bool) or not isinstance(source, int | str):
            return "names an input in `from` that is neither a call's position nor a text"
        if isinstance(source, int) and source < 1:
            return "names a call in `from` by a position under 1"
        if isinstance(source, str) and not 1 <= len(source) <= MAX_FROM_TEXT:
            return f"names an input in `from` by a text of more than {MAX_FROM_TEXT} characters"
    return None


def figures_problem(value: Any) -> str | None:
    """Why `value` (`figures.json`, parsed) is not a script's figures; `None` when it is. The rules of
    `tranibor_core.recipe_trace.figures_problem`, which the API reads them back with."""
    if not isinstance(value, dict):
        return "it is a JSON object, one entry per figure"
    if len(value) > MAX_FIGURES:
        return f"it holds {len(value)} figures, and at most {MAX_FIGURES}"
    for name, figure in value.items():
        if not isinstance(name, str) or not 1 <= len(name) <= MAX_FIGURE_NAME or _CONTROL.search(name):
            return f"a figure's name is 1 to {MAX_FIGURE_NAME} characters, with no control character"
        said = _figure_problem(figure)
        if said is not None:
            return f"the figure `{name}` {said}"
    return None


def _figures(out: Path) -> tuple[dict[str, Any] | None, str | None]:
    """The figures the script wrote in `out/figures.json`, or none and why they were refused; none and no
    sentence when it wrote no such file."""
    path = out / FIGURES
    if not path.exists() and not path.is_symlink():
        return None, None
    refused = f"`{FIGURES}` is refused, and the run's files are delivered without its figures: "
    if path.is_symlink() or not path.is_file():
        return None, refused + "it is not a regular file"
    if path.stat().st_size > MAX_FIGURES_BYTES:
        return None, refused + f"it is more than {MAX_FIGURES_BYTES // 1024} KiB"
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None, refused + "it is not JSON"
    problem = figures_problem(value)
    if problem is not None:
        return None, refused + problem
    return value, None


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


def _run(work: Path, argv: list[str], env: dict[str, str], *, timeout_s: int) -> tuple[int, str | None, str]:
    """Runs the script in `work` with `argv`: its exit code, the tail of its output when it failed, and the
    tail of its standard output whatever its end (`PRINTED_CHARS`)."""
    error: str | None = None
    printed = ""
    try:
        done = subprocess.run(  # noqa: S603 - argv, never a shell line; the script is the person's confirmed one
            argv,
            cwd=work,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
        exit_code = done.returncode
        printed = (done.stdout or "").strip()[-PRINTED_CHARS:]
        if exit_code != 0:
            error = _tail(done.stderr or done.stdout) or f"the script exited with {exit_code}"
    except subprocess.TimeoutExpired as stopped:
        exit_code = 124
        error = f"the script ran for more than {timeout_s} seconds and was stopped"
        out = stopped.stdout
        printed = (out.decode("utf-8", "replace") if isinstance(out, bytes) else out or "").strip()
        printed = printed[-PRINTED_CHARS:]
    return exit_code, error, printed


def make(workspace: Path, *, python: str, timeout_s: int, socket: str | None = None) -> dict[str, Any]:
    """Runs the script of the workspace's fields on its inputs; returns the job's document, written too.
    `socket` is the tool bridge's, for a recipe that names tools."""
    run = workspace / RUN_DIR
    question, script, fields = _fields(run)
    parameters, values = fields.get("parameters"), fields.get("params")
    with_tools = bool(fields.get("tools"))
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
    refused_params = params_problem(parameters, values)
    exit_code: int | None
    error: str | None
    printed = ""
    if refused_params is not None:
        # Values that do not fit what the recipe declares: the script is not run on them.
        exit_code, error = None, f"the recipe's parameters are refused: {refused_params}"
    elif (error := _client(run, work, socket) if with_tools else None) is not None:
        exit_code = NOT_RUN
    else:
        if parameters is not None:
            written = json.dumps(values or {}, ensure_ascii=False, indent=2) + "\n"
            (work / PARAMS_FILE).write_text(written, encoding="utf-8")
        argv = [python, "-I", "-c", BOOTSTRAP, SCRIPT] if with_tools else [python, "-I", SCRIPT]
        exit_code, error, printed = _run(
            work, argv, _environment(work, socket if with_tools else None), timeout_s=timeout_s
        )
    refused: list[str] = []
    kept = _kept(work / "out", refused)
    figures, figures_refused = _figures(work / "out") if exit_code is not None else (None, None)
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
        "printed": printed,
        "figures": figures,
        "figures_refused": figures_refused,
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

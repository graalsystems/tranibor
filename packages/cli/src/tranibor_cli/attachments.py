# SPDX-License-Identifier: Apache-2.0
"""`tranibor items attach` and `tranibor items files`: hand files to a work item from the terminal (S85-19).

The route is ADR 0201's, `POST /work-items/{id}/files` (multipart, the field `files` repeated, right
`item:control`); the files handed so far are the work item's artefacts whose `handed_by` is set, read from
`GET /work-items/{id}/artifacts`. The API offers no way to take a handed file back, so there is no `remove`
command: a same-named file handed again is a new revision (ADR 0201 §5).

The functions above the commands are the logic and import no UI toolkit: the chat workspace's `/attach`
(S85-19) calls them too. A local problem (a path that is not a readable file, two files of one name) raises
`AttachError` before anything is sent; a refusal of the API is turned into a sentence by `explain`.
"""

from __future__ import annotations

import mimetypes
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

import typer
from rich.table import Table

from . import theme
from .client import ApiError, Client

#: The API reads at most this many files of one request (`request.form(max_files=50)`).
MAX_FILES = 50
#: The ceiling of a project's limit for a handed file (ADR 0201 §3: 50 MiB at most). A bigger file is refused
#: here: the API would refuse it too, after the CLI had read it whole into memory.
MAX_FILE_BYTES = 50 * 1024 * 1024


class AttachError(RuntimeError):
    """A problem the person can fix before anything is sent: a missing path, a directory, a repeated name."""


@dataclass(frozen=True)
class Upload:
    """One file ready to send: the name the API will slug, the bytes and a media type hint."""

    name: str
    data: bytes
    media_type: str

    def part(self, field: str = "files") -> tuple[str, tuple[str, bytes, str]]:
        return field, (self.name, self.data, self.media_type)


def read_uploads(paths: list[Path]) -> list[Upload]:
    """Read every path, or raise `AttachError` naming the first problem. Nothing is sent by this."""
    if not paths:
        raise AttachError("name at least one file")
    if len(paths) > MAX_FILES:
        raise AttachError(f"{len(paths)} files: at most {MAX_FILES} can be handed in one go")
    uploads: list[Upload] = []
    for given in paths:
        path = given.expanduser()
        if path.is_dir():
            raise AttachError(f"{path} is a directory: name the files in it")
        if not path.is_file():
            raise AttachError(f"{path}: no such file")
        try:
            size = path.stat().st_size
            if size > MAX_FILE_BYTES:
                raise AttachError(f"{path} is {size} bytes: a work item takes {MAX_FILE_BYTES} at most")
            data = path.read_bytes()
        except OSError as exc:
            raise AttachError(f"cannot read {path}: {exc.strerror or exc}") from None
        media = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        uploads.append(Upload(path.name, data, media))
    names = [u.name for u in uploads]
    repeated = sorted({n for n in names if names.count(n) > 1})
    if repeated:
        raise AttachError("these file names are given twice, none was sent: " + ", ".join(repeated))
    return uploads


#: A discussion's files (ADR 0237 §1, S63-70): 25 MiB each (the API's default), 20 at most, API types only.
#: `tests/web/test_discussion_file_types.py` fails when these and the API's drift apart.
DISCUSSION_MAX_FILE_BYTES = 25 * 1024 * 1024
DISCUSSION_MAX_FILES = 20
DISCUSSION_EXTENSIONS = (
    "docx", "pptx", "xlsx", "pdf", "md", "markdown", "txt", "html", "htm", "yaml", "yml", "json", "toml",
    "csv", "tsv",
)  # fmt: skip


def check_for_discussion(paths: list[Path], held: int = 0) -> None:
    """Refuse at the drop, before a byte is read: type, size, count (`held` = files the discussion has)."""
    if not paths:
        raise AttachError("name at least one file")
    if held + len(paths) > DISCUSSION_MAX_FILES:
        raise AttachError(
            f"a discussion holds {DISCUSSION_MAX_FILES} files at most ({held} there already, "
            f"{len(paths)} given): none was sent"
        )
    for given in paths:
        path = given.expanduser()
        if path.is_dir():
            raise AttachError(f"{path} is a directory: name the files in it")
        if not path.is_file():
            raise AttachError(f"{path}: no such file")
        if path.suffix.lower().lstrip(".") not in DISCUSSION_EXTENSIONS:
            raise AttachError(
                f"{path.name}: a discussion reads {', '.join(DISCUSSION_EXTENSIONS)} files, not "
                f"{path.suffix or 'this kind'}: none was sent"
            )
        try:
            size = path.stat().st_size
        except OSError as exc:
            raise AttachError(f"cannot read {path}: {exc.strerror or exc}") from None
        if size > DISCUSSION_MAX_FILE_BYTES:
            raise AttachError(
                f"{path.name} is {size} bytes: a discussion takes {DISCUSSION_MAX_FILE_BYTES} at most"
            )


def read_discussion_uploads(paths: list[Path], held: int = 0) -> list[Upload]:
    check_for_discussion(paths, held)
    uploads: list[Upload] = []
    for given in paths:
        path = given.expanduser()
        try:
            data = path.read_bytes()
        except OSError as exc:
            raise AttachError(f"cannot read {path}: {exc.strerror or exc}") from None
        uploads.append(
            Upload(path.name, data, mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        )
    return uploads


def discussion_files_path(conversation: str) -> str:
    return f"/me/conversations/{conversation}/files"


def attach_path(work_item: str) -> str:
    return f"/work-items/{work_item}/files"


def attach(api: Client, work_item: str, paths: list[Path]) -> list[dict[str, Any]]:
    """Hand the files to the work item; the API's list of the artefacts it made (`Artifact`)."""
    uploads = read_uploads(paths)
    return list(api.post(attach_path(work_item), files=[u.part() for u in uploads]) or [])


def handed(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The revisions a person or an application handed, out of all of a work item's artefacts."""
    return [row for row in rows if row.get("handed_by")]


def list_handed(api: Client, work_item: str) -> list[dict[str, Any]]:
    return handed(list(api.get_pages(f"/work-items/{work_item}/artifacts")))


def explain(exc: ApiError) -> str:
    """The API's refusal as a sentence to act on. The API words most refusals well (the workflow takes no
    file, the type and the accepted ones, the size and the limit, the files that clash, a terminal work item,
    a start that waits for files): they are kept, with the status. Two get a hint the API cannot give."""
    message = str(exc)
    if exc.status_code == 403:
        return f"{message}\n  handing files needs at least the contributor role on the work item's project"
    if exc.status_code == 404:
        return f"{message}\n  no work item of that id is visible to you (`tranibor items list <project>`)"
    return message


def attached_summary(rows: list[dict[str, Any]]) -> list[str]:
    """One line per artefact the API answered: `name vN · type · size`."""
    return [f"{r['name']} v{r['version']} · {r['type']} · {r['size']} bytes" for r in rows]


def handed_table(rows: list[dict[str, Any]]) -> Table:
    table = Table("name", "version", "type", "size", "handed by", "when", "digest")
    for row in rows:
        table.add_row(
            row["name"],
            str(row["version"]),
            row["type"],
            str(row["size"]),
            str(row.get("handed_by") or ""),
            str(row.get("created_at") or "")[:19],
            str(row["digest"])[:19],
        )
    return table


# ───────────────────────────── commands ─────────────────────────────


def _api() -> Client:
    from . import main

    return main.TransportSafeClient()


def _fail(message: str) -> None:
    from . import main

    main.fail(message)


def _json(payload: Any) -> None:
    import json
    import sys

    sys.stdout.write(json.dumps(payload, indent=2) + "\n")


def attach_command(
    work_item: Annotated[str, typer.Argument(help="the work item's id")],
    files: Annotated[list[Path], typer.Argument(help="the files to hand to it", exists=False)],
    as_json: Annotated[bool, typer.Option("--json", help="print the API's list as JSON")] = False,
) -> None:
    """Hand files to a work item (what its workflow's `attachments` accepts); a step reads them as inputs."""
    try:
        rows = attach(_api(), work_item, files)
    except AttachError as exc:
        _fail(str(exc))
        return
    except ApiError as exc:
        _fail(explain(exc))
        return
    if as_json:
        _json(rows)
        return
    out = theme.console()
    for line in attached_summary(rows):
        out.print(f"[green]✓[/green] handed {line}")
    out.print(f"{len(rows)} file(s) on {work_item}; `tranibor items files {work_item}` lists them")


def files_command(
    work_item: Annotated[str, typer.Argument(help="the work item's id")],
    as_json: Annotated[bool, typer.Option("--json", help="print the artefacts as JSON")] = False,
) -> None:
    """The files handed to a work item, by a person or an application (a step's outputs are not listed)."""
    try:
        rows = list_handed(_api(), work_item)
    except ApiError as exc:
        _fail(explain(exc))
        return
    if as_json:
        _json(rows)
    elif not rows:
        theme.console().print("no file handed to this work item yet")
    else:
        theme.console().print(handed_table(rows))

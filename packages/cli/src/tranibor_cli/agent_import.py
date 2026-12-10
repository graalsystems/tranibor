# SPDX-License-Identifier: Apache-2.0
"""`tranibor agent import`: bring an agent in from a repository or a file (ADR 0260, S91-27); `tranibor
agent export`: write an agent's definition as the platform enforces it (ADR 0249, S90-22).

It previews first (nothing is written), prints what the source holds and the gate of each item, then
applies every item that has a gate to go through (or the ones named with `--item`), naming the pinned
commit and the digest: if the source moved in between, the API answers 409 and nothing is applied. The
answer says, item by item, what was created, what waits for whom and what was refused.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

import typer
from rich.console import Console

from .client import ApiError

agent_app = typer.Typer(
    help="Agents: import one from a repository or a file (ADR 0260), export one's definition (ADR 0249)"
)
console = Console()


def _show(preview: dict[str, Any]) -> None:
    where = f"{preview['url']} at {preview['sha'][:12]}" if preview.get("url") else "the uploaded file"
    console.print(f"{where}  {preview['digest'][:19]}", markup=False, highlight=False)
    for item in preview["items"]:
        mark = "+" if item["applicable"] else ("?" if item.get("outcome") == "waits" else "-")
        mark = "!" if item.get("problem") else mark
        label = f"{mark} {item['shape']} {item['path']}"
        console.print(label, markup=False, highlight=False)
        for line in [item.get("problem"), *item.get("notes", [])]:
            if line:
                console.print(f"    {line}", markup=False, highlight=False, soft_wrap=True)
        if item.get("ignored"):
            console.print(
                f"    ignored, computed by the platform: {', '.join(item['ignored'])}",
                markup=False,
                highlight=False,
                soft_wrap=True,
            )
        if item.get("outcome") == "waits":
            console.print("    waits for a second person", markup=False, highlight=False)
        if item.get("outcome", "listed") == "listed" and not item["applicable"] and not item.get("problem"):
            console.print(
                f"    not created here: {item['why']}", markup=False, highlight=False, soft_wrap=True
            )


def _report(result: dict[str, Any]) -> None:
    for title, key in (("created", "created"), ("waiting", "waiting"), ("refused", "refused")):
        for row in result.get(key) or []:
            console.print(
                f"{title} {row['shape']} {row.get('ref') or row['path']}: {row['detail']}",
                markup=False,
                highlight=False,
                soft_wrap=True,
            )
            if row.get("waits_for"):
                console.print(
                    f"    waits for: {row['waits_for']}", markup=False, highlight=False, soft_wrap=True
                )


@agent_app.command("import")
def import_agent(
    source: Annotated[
        str, typer.Argument(help="A github.com or gitlab.com repository URL, or a YAML/JSON file.")
    ],
    ref: Annotated[str, typer.Option(help="A branch, a tag or a commit (repository only).")] = "HEAD",
    path: Annotated[str, typer.Option(help="A folder of the repository.")] = "",
    item: Annotated[
        list[str] | None, typer.Option(help="An item to apply (repeatable). Default: every item with a gate.")
    ] = None,
    slug: Annotated[str | None, typer.Option(help="Override the declared slug (one item).")] = None,
    org: Annotated[str | None, typer.Option(help="The organisation (default: the profile's).")] = None,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Preview only, create nothing.")] = False,
) -> None:
    """Preview what a repository or a file holds, then apply it item by item. Each item goes through
    its own gate: created, waiting for a second person, or refused; a script skill is only listed."""
    from .knowledge import _client, _fail, _org

    file = Path(source)
    if file.is_file():
        origin: dict[str, Any] = {"document": file.read_text(encoding="utf-8")}
    elif source.startswith("https://"):
        origin = {"url": source, "path": path}
    else:
        _fail(f"`{source}` is neither a file nor an https repository URL")
        return
    api = _client()
    base = f"/orgs/{_org(org)}/agent-imports"
    try:
        preview = api.post(f"{base}/preview", json={**origin, **({"ref": ref} if "url" in origin else {})})
        _show(preview)
        if dry_run:
            return
        gated = [
            i["path"]
            for i in preview["items"]
            if i.get("outcome", "creates" if i["applicable"] else "listed") != "listed"
        ]
        chosen = list(item) if item else gated
        if not chosen:
            _fail("nothing to apply here")
            return
        body: dict[str, Any] = {**origin, "digest": preview["digest"]}
        if preview.get("sha"):
            body["sha"] = preview["sha"]
        if slug:
            if len(chosen) != 1:
                _fail("--slug names one item: choose it with --item")
                return
            created = api.post(f"{base}/apply", json={**body, "item": chosen[0], "slug": slug})
            console.print(f"created agent {created['slug']}", markup=False, highlight=False)
            return
        result = api.post(f"{base}/apply-items", json={**body, "items": chosen})
        _report(result)
    except ApiError as exc:
        _fail(str(exc))
    finally:
        api.close()


#: The file extension of each format of the export.
EXTENSIONS = {"json": "json", "yaml": "yaml", "markdown": "md"}


@agent_app.command("export")
def export_agent(
    slug: Annotated[str, typer.Argument(help="The agent's slug.")],
    project: Annotated[
        str | None, typer.Option(help="Resolve it in this project. Without: the version alone.")
    ] = None,
    version: Annotated[
        int | None, typer.Option(min=1, help="The version (default: the project's, else the latest).")
    ] = None,
    format: Annotated[str, typer.Option(help="json, yaml or markdown (a sheet to read).")] = "json",
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="The file to write; `-` prints it. Default: <slug>-v<n>.<ext>."),
    ] = None,
    org: Annotated[str | None, typer.Option(help="The organisation (default: the profile's).")] = None,
) -> None:
    """Write the agent's definition as the platform enforces it: what it can do and who approves, what it
    cannot do and why, what it reads, its bounds and its computed autonomy level (ADR 0249). The file is
    the API's answer as served: the document validates against `agent-export.schema.json`."""
    from .knowledge import _client, _fail, _org

    if format not in EXTENSIONS:
        _fail(f"--format is one of {', '.join(EXTENSIONS)}, not `{format}`")
        return
    params: dict[str, Any] = {"format": format}
    if project:
        params["project"] = project
    if version:
        params["version"] = version
    api = _client()
    try:
        response = api.get_raw(f"/orgs/{_org(org)}/agents/{slug}/export", params=params)
    except ApiError as exc:
        _fail(str(exc))
        return
    finally:
        api.close()
    if output is not None and str(output) == "-":
        typer.echo(response.text, nl=False)
        return
    served = _served_version(response, version)
    target = output or Path(
        f"{slug}-v{served}.{EXTENSIONS[format]}" if served else f"{slug}.{EXTENSIONS[format]}"
    )
    target.write_bytes(response.content)
    where = f"in `{project}`" if project else "for the version alone"
    console.print(f"wrote {target} ({format}, {where})", markup=False, highlight=False)


def _served_version(response: Any, asked: int | None) -> int | None:
    """The version the API exported: the one asked for, else the one its file name names."""
    if asked:
        return asked
    disposition = str(response.headers.get("content-disposition") or "")
    name = disposition.partition('filename="')[2].partition('"')[0]
    number = name.rpartition("-v")[2].partition(".")[0]
    return int(number) if number.isdigit() else None

# SPDX-License-Identifier: Apache-2.0
"""`tranibor agent import`: bring an agent in from a repository or a file (ADR 0260, S91-27).

It previews first (nothing is written), prints what the source holds and the gate of each item, then
applies the one declarative agent the preview listed, naming the pinned commit and the digest: if the
source moved in between, the API answers 409 and nothing is created.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

import typer
from rich.console import Console

from .client import ApiError

agent_app = typer.Typer(help="Agents: import one from a repository or a file (ADR 0260)")
console = Console()


def _show(preview: dict[str, Any]) -> None:
    where = f"{preview['repo']} at {preview['sha'][:12]}" if preview.get("repo") else "the uploaded file"
    console.print(f"{where}  {preview['digest'][:19]}", markup=False, highlight=False)
    for item in preview["items"]:
        mark = "+" if item["applicable"] else ("!" if item.get("problem") else "-")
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
        if not item["applicable"] and not item.get("problem"):
            console.print(
                f"    not created here: {item['why']}", markup=False, highlight=False, soft_wrap=True
            )


@agent_app.command("import")
def import_agent(
    source: Annotated[
        str, typer.Argument(help="A github.com or gitlab.com repository URL, or a YAML/JSON file.")
    ],
    ref: Annotated[str, typer.Option(help="A branch, a tag or a commit (repository only).")] = "HEAD",
    path: Annotated[str, typer.Option(help="A folder of the repository.")] = "",
    item: Annotated[str | None, typer.Option(help="The item to create, when several can be.")] = None,
    slug: Annotated[str | None, typer.Option(help="Override the declared slug.")] = None,
    org: Annotated[str | None, typer.Option(help="The organisation (default: the profile's).")] = None,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Preview only, create nothing.")] = False,
) -> None:
    """Preview what a repository or a file holds, then create its declarative agent. A plugin,
    hosted sources or a script skill keeps its own gate and is listed, not created."""
    from .knowledge import _client, _fail, _org

    file = Path(source)
    if file.is_file():
        origin: dict[str, Any] = {"document": file.read_text(encoding="utf-8")}
    elif source.startswith("https://"):
        origin = {"repo_url": source, "path": path}
    else:
        _fail(f"`{source}` is neither a file nor an https repository URL")
        return
    api = _client()
    base = f"/orgs/{_org(org)}/agent-imports"
    try:
        preview = api.post(
            f"{base}/preview", json={**origin, **({"ref": ref} if "repo_url" in origin else {})}
        )
        _show(preview)
        creatable = [i["path"] for i in preview["items"] if i["applicable"]]
        if dry_run:
            return
        if item is None:
            if len(creatable) != 1:
                _fail(
                    "nothing to create here"
                    if not creatable
                    else f"several agents: choose one with --item ({', '.join(creatable)})"
                )
                return
            item = creatable[0]
        body: dict[str, Any] = {**origin, "digest": preview["digest"], "item": item}
        if preview.get("sha"):
            body["sha"] = preview["sha"]
        if slug:
            body["slug"] = slug
        created = api.post(f"{base}/apply", json=body)
        console.print(f"created agent {created['slug']}", markup=False, highlight=False)
    except ApiError as exc:
        _fail(str(exc))
    finally:
        api.close()

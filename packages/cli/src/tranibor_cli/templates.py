# SPDX-License-Identifier: Apache-2.0
"""`tranibor admin templates`: the platform's project templates, read and written as manifests (#1075).

A template is a manifest (`template.schema.json`): a file is the natural way to author one, so these commands
read it into a file and write it back from one. They call `GET /templates/{name}` and `PUT /templates/{name}`;
writing needs the platform administrator, and the API validates the manifest against its schema.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

import typer
import yaml
from rich.console import Console

templates_app = typer.Typer(help="The platform's project templates: read and write their manifests")
console = Console()


@templates_app.command("get")
def templates_get(
    name: Annotated[str, typer.Argument(help="The template's name")],
    output: Annotated[
        Path | None, typer.Option("--output", "-o", help="Write the manifest to this file; stdout otherwise")
    ] = None,
) -> None:
    """A template's manifest, as YAML: its latest version, the one a project created from it gets."""
    from . import main

    detail: dict[str, Any] = main.client().get(f"/templates/{name}")
    text = yaml.safe_dump(detail.get("manifest") or {}, sort_keys=False, allow_unicode=True)
    if output is None:
        typer.echo(text, nl=False)
        return
    output.write_text(text, encoding="utf-8")
    state = "published" if detail.get("is_published") else "draft"
    console.print(f"[green]✓[/green] {name} v{detail.get('version')} ({state}) written to {output}")


@templates_app.command("put")
def templates_put(
    file: Annotated[Path, typer.Option("--file", "-f", help="The manifest, YAML or JSON", exists=True)],
    published: Annotated[
        bool | None,
        typer.Option(
            "--publish/--draft",
            help="Offer it in the project wizard, or not; the same version keeps its state otherwise",
        ),
    ] = None,
    repo_url: Annotated[str | None, typer.Option(help="Where the template's sources live")] = None,
) -> None:
    """Create or update a template from its manifest: the name and version are the manifest's own
    (`metadata.name`, `metadata.version`). Platform administrators only."""
    from . import main

    try:
        manifest = yaml.safe_load(file.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        main.fail(f"{file} is not YAML: {exc}")
        return
    found = manifest.get("metadata") if isinstance(manifest, dict) else None
    metadata: dict[str, Any] = found if isinstance(found, dict) else {}
    name = metadata.get("name")
    if not isinstance(name, str) or not name:
        main.fail(f"{file} names no template: `metadata.name` is missing")
        return
    api = main.client()
    if published is None or repo_url is None:
        # Writing a version again keeps what it was, unless the command says otherwise: a published template
        # must not go back to a draft because its manifest was edited.
        current = _current(api, name)
        if current is not None and current.get("version") == metadata.get("version"):
            published = bool(current.get("is_published")) if published is None else published
            repo_url = current.get("repo_url") if repo_url is None else repo_url
    body = {"manifest": manifest, "repo_url": repo_url, "is_published": bool(published)}
    written: dict[str, Any] = api.put(f"/templates/{name}", json=body)
    state = "published" if written.get("is_published") else "draft"
    console.print(f"[green]✓[/green] {written.get('name')} v{written.get('version')} saved ({state})")


def _current(api: Any, name: str) -> dict[str, Any] | None:
    from .client import ApiError

    try:
        found: dict[str, Any] = api.get(f"/templates/{name}", quiet=True)
    except ApiError as exc:
        if exc.status_code == 404:
            return None
        raise
    return found

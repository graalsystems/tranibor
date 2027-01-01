# SPDX-License-Identifier: Apache-2.0
"""`tranibor app`: the screens a partner ships, seen while they are written (S112-42), offline — no API is
called, no account is needed."""

from __future__ import annotations

import webbrowser
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any

import typer
import yaml
from rich.console import Console

if TYPE_CHECKING:
    from tranibor_contracts import Workflow

# The preview's modules are imported by each command: they load the whole core (S62-07).

apps_app = typer.Typer(help="Apps: the screens a plugin ships to its customers (ADR 0391)")
console = Console()

_App = Annotated[str | None, typer.Option("--app", help="Which app, when the plugin ships several.")]
_Role = Annotated[str | None, typer.Option("--role", help="Seen by this role (default: the first).")]
_HEADER = """\
# Example data for `tranibor app preview`. It is not part of the plugin: nothing packs it.
"""


def _say(line: str) -> None:
    console.print(line, markup=False, highlight=False, soft_wrap=True)


def _stop(problems: list[str]) -> None:
    console.print("[red]✗[/red] cannot go on:")
    for problem in problems:
        _say(f"  - {problem}")
    raise typer.Exit(1)


# -- a first plugin, for an empty folder ------------------------------------------------------------------


def _scaffold(root: Path, name: str) -> dict[str, Any]:
    """The smallest plugin with an app, by file."""
    workflow = {
        "apiVersion": "tranibor/v1",
        "kind": "Workflow",
        "metadata": {
            "name": "request",
            "version": 1,
            "inputs": {
                "type": "object",
                "required": ["name"],
                "properties": {
                    "name": {"type": "string", "title": "Name"},
                    "message": {"type": "string", "title": "Message"},
                },
            },
        },
        "actors": {"owner": {"type": "human", "group": "owner"}},
        "states": {
            "open": {"display": "Open", "kind": "wait"},
            "done": {"display": "Done", "terminal": True},
        },
        "transitions": [{"id": "t-done", "from": "open", "to": "done", "by": "owner"}],
    }
    template = {
        "apiVersion": "tranibor/v1",
        "kind": "Template",
        "metadata": {"name": name, "version": "1.0.0", "display": name, "description": "A first app."},
        "requires": {"connectors": {}},
        "defaults": {"workflows": ["workflows/request.yaml"], "default_workflow": "request"},
        "inputs": [],
        "steps": [],
    }
    app = {
        "apiVersion": "tranibor/v1",
        "kind": "App",
        "metadata": {"name": name, "display": name, "description": "A first app.", "language": "en"},
        "template": name,
        "roles": {"owner": {"display": "Owner", "answers_for": ["owner"]}},
        "screens": [
            {
                "id": "today",
                "title": "Today",
                "icon": "sun",
                "blocks": [
                    {
                        "id": "requests",
                        "type": "decisions",
                        "empty": "Nothing waits for you.",
                        "source": {"workflow": "request", "states": ["open"]},
                        "card": {"title": "{fields.name}", "text": "fields.message"},
                        "choices": [
                            {"id": "done", "label": "Done", "transition": "t-done", "tone": "primary"}
                        ],
                    },
                    {
                        "id": "new",
                        "type": "start",
                        "start": {"workflow": "request", "label": "Add", "fields": ["name", "message"]},
                    },
                ],
            }
        ],
    }
    plugin = {
        "apiVersion": "tranibor/v1",
        "kind": "Plugin",
        "metadata": {
            "name": name,
            "version": "0.1.0",
            "publisher": "Your company",
            "license": "Apache-2.0",
            "description": "A first app.",
            "core": ">=0.34.0",
        },
        "requires": {"plugins": [], "connectors": {}},
        "contents": {"templates": [f"templates/{name}"], "apps": [f"apps/{name}.yaml"]},
    }
    return {
        "plugin.yaml": plugin,
        f"templates/{name}/manifest.yaml": template,
        f"templates/{name}/workflows/request.yaml": workflow,
        f"apps/{name}.yaml": app,
    }


def _write(path: Path, document: Any, header: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = yaml.safe_dump(document, sort_keys=False, allow_unicode=True, width=100)
    path.write_text(header + text, encoding="utf-8")


def _name_of(root: Path) -> str:
    kept = "".join(c if c.isascii() and c.isalnum() else "-" for c in root.name.lower()).strip("-")
    return kept if kept[:1].isalpha() and len(kept) > 1 else "my-app"


# -- example data -----------------------------------------------------------------------------------------


def _sample(name: str, schema: Any, number: int) -> Any:
    schema = schema if isinstance(schema, dict) else {}
    if "default" in schema:
        return schema["default"]
    if schema.get("enum"):
        return schema["enum"][0]
    kind = schema.get("type")
    if kind == "number":
        return 120.5 * number
    if kind == "integer":
        return number
    if kind == "boolean":
        return True
    if kind == "array":
        return []
    if kind == "object":
        return {}
    if schema.get("format") == "date":
        return datetime.now(UTC).date().isoformat()
    if schema.get("format") == "date-time":
        return f"{datetime.now(UTC).date().isoformat()}T10:00:00Z"
    return f"Example {str(schema.get('title') or name).lower()} {number}"


def example_of(app: dict[str, Any], workflows: dict[str, Workflow]) -> dict[str, Any]:
    """Two work items in each state the app's blocks show, their fields from the workflow's inputs and their
    outputs from what the cards read."""
    from tranibor_core.plugins import app_cards

    blocks = [b for screen in app["screens"] for b in screen["blocks"] if "source" in b]
    items: list[dict[str, Any]] = []
    for name, workflow in workflows.items():
        mine = [b for b in blocks if b["source"]["workflow"] == name]
        if not mine:
            continue
        states = [s for b in mine for s in b["source"].get("states") or [workflow.initial_state]]
        read = sorted({n for b in mine for n in app_cards.outputs_named(b)})
        documents = {n for b in mine for n in (b.get("card") or {}).get("documents") or []}
        typed = {k: str(v) for t in workflow.transitions for k, v in (t.output_types or {}).items()}
        photos = any((b.get("card") or {}).get("photos") for b in mine)
        inputs = (workflow.metadata.inputs or {}).get("properties") or {}
        for state in dict.fromkeys(states):
            # Left empty, so that the preview shows the words the app starts them from.
            to_write = {
                edit["field"]
                for b in mine
                if state in (b["source"].get("states") or [workflow.initial_state])
                for choice in b.get("choices") or []
                for edit in choice.get("edit") or []
                if "write" in edit
            }
            for number in (1, 2):
                fields = {f: _sample(f, spec, number) for f, spec in inputs.items() if f not in to_write}
                item: dict[str, Any] = {"workflow": name, "state": state, "fields": fields}
                outputs = {n: f"Example {n} {number}" for n in read if n not in documents}
                files = {n: typed.get(n, "pdf") for n in read if n in documents}
                if outputs:
                    item["outputs"] = outputs
                if files:
                    item["files"] = files
                if photos:
                    item["photos"] = [f"photo-{number}.jpg"]
                items.append(item)
    properties = (app.get("settings") or {}).get("properties") or {}
    settings = {name: _sample(name, spec, 1) for name, spec in properties.items()}
    return {
        "customer": "Example customer",
        "partner": "Your company",
        "time_zone": "UTC",
        **({"settings": settings} if settings else {}),
        "items": items,
    }


@apps_app.command("example")
def example(
    path: Annotated[Path, typer.Argument(file_okay=False, help="The plugin directory, or an empty one.")],
    app: Annotated[
        str | None, typer.Option("--app", help="Which app, when the plugin ships several.")
    ] = None,
    force: Annotated[bool, typer.Option("--force", help="Replace the example data already there.")] = False,
) -> None:
    """Write example data for an app, `examples/apps/<name>.yaml`, from its workflows' inputs. In an empty
    folder, write a first plugin with an app too. The example data is not part of the plugin."""
    from tranibor_core.plugins import apps as app_files

    from .app_world import ProblemsError, app_of, example_ref

    if not path.exists() or not any(path.iterdir()):
        for ref, document in _scaffold(path, _name_of(path.resolve())).items():
            _write(path / ref, document)
            _say(f"✓ {path / ref}")
    try:
        plugin, document = app_of(path.resolve(), app)
        workflows = app_files.template_workflows(plugin, path.resolve(), document["template"]) or {}
    except ProblemsError as refused:
        _stop([f"{p.file}:{p.line}: {p.message}" for p in refused.problems])
        return
    target = path / example_ref(document["metadata"]["name"])
    if target.exists() and not force:
        _stop([f"{target} is already there: pass --force to replace it"])
    if not target.resolve().is_relative_to(path.resolve()):
        _stop([f"{target} is a link that leaves the plugin's folder"])
    _write(target, example_of(document, workflows), _HEADER)
    _say(f"✓ {target}")
    _say(f"Now: tranibor app preview {path}")


@apps_app.command("preview")
def preview(
    path: Annotated[Path, typer.Argument(exists=True, file_okay=False, help="The plugin directory.")],
    app: Annotated[
        str | None, typer.Option("--app", help="Which app, when the plugin ships several.")
    ] = None,
    role: Annotated[
        str | None, typer.Option("--role", help="Seen by this role (default: the first).")
    ] = None,
    language: Annotated[
        str | None, typer.Option("--language", help="en or fr (default: the app's own).")
    ] = None,
    width: Annotated[int | None, typer.Option("--width", help="Screen width: 360, 390 or 768.")] = None,
    port: Annotated[int, typer.Option("--port", help="Port to listen on; 0 picks a free one.")] = 0,
    open_browser: Annotated[bool, typer.Option("--open/--no-open", help="Open the browser.")] = True,
) -> None:
    """Open an app of a plugin in the browser with its example data: no server, no account. Saving a file
    reloads the page; a file that is refused shows its errors, with the file and the line. Stop with Ctrl-C.
    A decision moves the example work item in memory only. A screen's own page is served from a second port
    under the platform's policy, and what the browser refuses is said here."""
    from .app_server import Preview, Server
    from .app_world import LANGUAGES, WIDTHS, example_ref, load

    if width is not None and width not in WIDTHS:
        _stop([f"--width is one of {', '.join(map(str, WIDTHS))}"])
    if language is not None and language not in LANGUAGES:
        _stop([f"--language is one of {', '.join(LANGUAGES)}"])
    root = path.resolve()
    watched = Preview(root, lambda: load(root, app=app, role=role, language=language), _say)
    if watched.world is not None and not (root / example_ref(watched.world.slug)).is_file():
        _say(f"No example data: the screens are empty. Write some: tranibor app example {path}")
    try:
        server = Server(watched, width=width, port=port)
    except OSError as exc:
        _stop([f"cannot listen on port {port}: {exc.strerror}"])
        return
    with server:
        _say(f"✓ {server.url}  (Ctrl-C to stop)")
        if open_browser:
            webbrowser.open(server.url)
        try:
            server.serve_forever(poll_interval=0.2)
        except KeyboardInterrupt:
            _say("stopped")

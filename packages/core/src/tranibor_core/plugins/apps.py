# SPDX-License-Identifier: Apache-2.0
"""Apps a plugin ships (ADR 0391): what `app.schema.json` cannot say.

`check` refuses an app that would show nothing, offer a choice nobody can take, or fail at the first tap,
and warns where a message would wait in the partner's console instead of leaving. It reads the app with the
workflows of its template, the agents and the assistants of the plugin. Every problem names the file, then
the place by its ids (`screens/<screen>/blocks/<block>/choices/<choice>`), then what would be right.

Everything read here was written by a partner and is hostile: files are bounded before they are parsed
(size, depth, what YAML aliases expand to), paths stay inside the plugin, and a custom page is refused what
a browser and `html.parser` could read differently. Pure functions: no database, no network.
"""

from __future__ import annotations

import base64
import hashlib
import math
import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from fnmatch import fnmatchcase
from html.parser import HTMLParser
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml
from jinja2 import TemplateSyntaxError, nodes
from jinja2.sandbox import SandboxedEnvironment
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from tranibor_contracts import DecisionActor, HumanActor, Workflow, load_schema
from tranibor_contracts.workflow import Transition

from ..dsl import template_yaml
from ..dsl.parser import parse_workflow
from ..dsl.validator import deployment_issues
from ..errors import TraniborError, ValidationError
from ..paths import PathOutsideError, inside
from . import app_personal

if TYPE_CHECKING:
    from . import Plugin

#: An app, a template's manifest or a workflow read for an app, at most.
MAX_DOCUMENT_BYTES = 256 * 1024
#: How deep a document may nest, and how many values it may hold once its aliases are written out.
MAX_DEPTH = 32
MAX_NODES = 50_000
MAX_PAGE_BYTES = 512 * 1024
MAX_ICON_BYTES = 512 * 1024
MIN_ICON_PIXELS = 512

#: The effect by which a workflow sends a text message from the person's phone (ADR 0394).
PHONE_EFFECT = "phone.message"
CONNECTOR_EFFECT = "connector.call"

_COMMON_KEYS = ("id", "type", "title", "help", "empty")
#: What a block of each type takes beside `_COMMON_KEYS`, and what it cannot do without.
BLOCK_KEYS: dict[str, tuple[str, ...]] = {
    "text": ("text",),
    "total": ("source", "value", "opens"),
    "decisions": ("source", "card", "choices", "all_at_once"),
    "list": ("source", "card", "opens"),
    "agenda": ("source", "card", "date", "opens"),
    "start": ("start",),
    "conversation": ("assistant",),
}
_REQUIRED_KEYS: dict[str, tuple[str, ...]] = {
    "text": ("text",),
    "total": ("source", "value"),
    "decisions": ("source", "card", "choices"),
    "list": ("source", "card"),
    "agenda": ("source", "card", "date"),
    "start": ("start",),
    "conversation": ("assistant",),
}

_PATH = re.compile(r"(?!/)(?!.*\.\.)[A-Za-z0-9_./-]{1,200}")
_REFERENCE = re.compile(
    r"(fields\.[A-Za-z_][A-Za-z0-9_]{0,62}|outputs\.[a-z0-9][a-z0-9_-]{0,62}"
    r"|item\.(key|title|state|created_at|updated_at|closed_at))"
)
_BRACES = re.compile(r"\{([^{}]*)\}")
#: A value named where words are shown as they are written: the braces are missing, or are not read there.
_IN_WORDS = re.compile(r"\{\{|\{(fields|outputs|item|settings)\.")


class AppFileError(TraniborError):
    """A file of an app that is refused; `problems` lists every reason, each with its file."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("\n".join(problems))
        self.problems = problems


@dataclass(frozen=True, slots=True)
class Page:
    """What a custom page needs from its policy (S112-40)."""

    #: the SHA-256, in base64, of each inline script, over the text a browser hashes; in the page's order
    inline_scripts: tuple[str, ...] = ()
    #: the `/libs/…` files its scripts name, sorted; whether each exists is the server's to check
    libraries: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Icon:
    pixels: int


# -- reading ------------------------------------------------------------------------------------------


def secret_places(schema: Any, at: str = "") -> list[str]:
    """Where a schema of settings asks for a secret (`format: password`, `writeOnly` or `x-secret`), as paths
    of the schema, at any depth."""
    if isinstance(schema, list):
        return [p for n, part in enumerate(schema) for p in secret_places(part, f"{at}/{n}".lstrip("/"))]
    if not isinstance(schema, dict):
        return []
    if (
        schema.get("format") == "password"
        or schema.get("writeOnly") is True
        or schema.get("x-secret") is True
    ):
        return [at]
    return [p for key, part in schema.items() for p in secret_places(part, f"{at}/{key}".lstrip("/"))]


def secret_properties(schema: Mapping[str, Any]) -> set[str]:
    """The settings, by name, that hold a secret somewhere."""
    return {str(name) for name, part in (schema.get("properties") or {}).items() if secret_places(part)}


def _bytes_of(root: Path, ref: str, limit: int) -> bytes:
    """A file of the plugin, inside it and within `limit`; `AppFileError` otherwise."""
    try:
        path = inside(root, ref)
        if not path.is_file():
            raise AppFileError([f"{ref}: file missing"])
        with path.open("rb") as handle:
            data = handle.read(limit + 1)
    except PathOutsideError:
        raise AppFileError([f"{ref}: goes outside the plugin's folder"]) from None
    except (OSError, ValueError) as exc:
        raise AppFileError([f"{ref}: cannot be read ({exc.__class__.__name__})"]) from None
    if len(data) > limit:
        raise AppFileError([f"{ref}: larger than {limit // 1024} KiB"])
    return data


def _check_shape(text: str, ref: str) -> None:
    """Refuses, before anything is built, a YAML text that nests too deep or whose aliases expand to too
    much: the events are read one by one and each alias counts for what it repeats."""
    sizes: dict[str, int] = {}
    open_nodes: list[tuple[str | None, int]] = []  # (anchor, values counted before it)
    total = 0
    for event in yaml.parse(text, Loader=yaml.SafeLoader):
        if isinstance(event, yaml.AliasEvent):
            if event.anchor not in sizes:
                raise AppFileError([f"{ref}: the alias `*{event.anchor}` repeats what holds it"])
            total += sizes[event.anchor]
        elif isinstance(event, yaml.ScalarEvent):
            total += 1
            if event.anchor:
                sizes[event.anchor] = 1
        elif isinstance(event, yaml.CollectionStartEvent):
            if event.anchor:
                sizes.pop(event.anchor, None)
            open_nodes.append((event.anchor, total))
            total += 1
            if len(open_nodes) > MAX_DEPTH:
                raise AppFileError([f"{ref}: nested more than {MAX_DEPTH} levels deep"])
        elif isinstance(event, yaml.CollectionEndEvent):
            anchor, before = open_nodes.pop()
            if anchor:
                sizes[anchor] = total - before
        if total > MAX_NODES:
            raise AppFileError(
                [f"{ref}: holds more than {MAX_NODES} values once its aliases are written out"]
            )


def _text_of(root: Path, ref: str) -> str:
    """A bounded YAML text of the plugin."""
    try:
        text = _bytes_of(root, ref, MAX_DOCUMENT_BYTES).decode("utf-8")
        _check_shape(text, ref)
    except (yaml.YAMLError, UnicodeDecodeError, RecursionError) as exc:
        raise AppFileError([f"{ref}: not readable YAML ({exc.__class__.__name__})"]) from None
    return text


def _not_json(value: Any, at: str) -> Iterator[str]:
    """Where a loaded document holds what JSON cannot: a key that is not text, a date, an infinity."""
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                yield f"{at or 'the document'}: the key `{key}` is not text: quote it"
                continue
            yield from _not_json(item, f"{at}/{key}" if at else key)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _not_json(item, f"{at}/{index}")
    elif not (value is None or isinstance(value, str | int | float)) or (
        isinstance(value, float) and not math.isfinite(value)
    ):
        yield f"{at}: `{str(value)[:60]}` is not a text, a number or a boolean: quote it"


def read_app(root: Path, ref: str) -> Any:
    """The document of an app file (or of a template's manifest), not yet checked; `AppFileError`."""
    text = _text_of(root, ref)
    try:
        doc = yaml.safe_load(text)
    except (yaml.YAMLError, ValueError, RecursionError) as exc:
        raise AppFileError([f"{ref}: not readable YAML ({exc.__class__.__name__})"]) from None
    if wrong := [f"{ref}:{problem}" for problem in _not_json(doc, "")]:
        raise AppFileError(wrong[:10])
    return doc


def named_files(doc: Any) -> list[str]:
    """The files a (possibly invalid) app document names, its icon and its pages, so that the plugin packs
    and digests them. What is not a path of the schema is left out here and reported by `check`."""
    if not isinstance(doc, dict):
        return []
    metadata, screens = doc.get("metadata"), doc.get("screens")
    named = [metadata.get("icon")] if isinstance(metadata, dict) else []
    named += [s.get("page") for s in screens if isinstance(s, dict)] if isinstance(screens, list) else []
    return [ref for ref in named if isinstance(ref, str) and _PATH.fullmatch(ref)]


def read_icon(root: Path, ref: str) -> Icon:
    """A PNG by its first bytes, square, 512 pixels at least, 512 KiB at most; its size from the header."""
    data = _bytes_of(root, ref, MAX_ICON_BYTES)
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR" or len(data) < 24:
        raise AppFileError([f"{ref}: the icon is not a PNG file"])
    width, height = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    if width != height or width < MIN_ICON_PIXELS:
        raise AppFileError(
            [f"{ref}: the icon is {width}x{height}: give a square of {MIN_ICON_PIXELS} pixels at least"]
        )
    return Icon(width)


# -- the custom page ------------------------------------------------------------------------------------

#: Elements refused wherever their opening stands, a script or a comment included: a text search does not
#: depend on how a parser reads what surrounds them.
_FORBIDDEN = re.compile(
    r"<(base|iframe|frame|frameset|object|embed|link|applet|portal|fencedframe|noscript|noembed|noframes"
    r"|xmp|plaintext)(?=[\t\n\f\r />]|$)",
    re.IGNORECASE,
)
#: What `html.parser` and a browser do not read alike.
_AMBIGUOUS = (
    (re.compile(r"\x00"), "holds a NUL character"),
    (re.compile(r"<!\["), "holds `<![`: a CDATA section is not read in HTML, remove it"),
    (re.compile(r"<!---?>|--!>"), "holds a comment closed as `<!-->` or `--!>`: write `<!-- … -->`"),
    (
        re.compile(r"</(script|style|textarea|title)(?![\t\n\f ]*>)", re.IGNORECASE),
        "holds a closing tag with more than its name: write `</script>`, and `<\\/script>` inside a script",
    ),
)
#: Elements whose content is read as text: unclosed, they swallow the rest of the page.
_TEXT_ELEMENTS = ("script", "style", "textarea", "title")
_MARKUP = re.compile(r"<[A-Za-z!?/]")
_LIBRARY = re.compile(r"/libs/(?!.*\.\.)[A-Za-z0-9._/-]+")
_ADDRESS_ATTRIBUTES = frozenset(
    {"src", "href", "xlink:href", "srcset", "poster", "background", "data", "ping", "cite", "manifest"}
)
#: An address of another host: a scheme that reaches the network, or `//host` (a browser reads `\` as `/`).
_FOREIGN = re.compile(r"(?:https?:|wss?:|ftps?:|file:|[/\\]{2})")
_CONTROLS = re.compile(r"[\x00-\x20\x7f-\xa0\u00ad\u200b-\u200f\u2028\u2029\ufeff]+")


class _PageReader(HTMLParser):
    def __init__(self, ref: str) -> None:
        super().__init__(convert_charrefs=True)
        self.ref = ref
        self.problems: list[str] = []
        self.hashes: list[str] = []
        self.libraries: set[str] = set()
        self._foreign = 0  # how deep in `svg` or `math`
        self._inside: str | None = None
        self._content: list[str] = []
        self._inline = False

    def refuse(self, what: str) -> None:
        self.problems.append(f"{self.ref}:line {self.getpos()[0]}: {what}")

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        names = {name for name, _ in attrs}
        for name, value in attrs:
            self._attribute(tag, name, value or "")
        if tag == "meta" and "http-equiv" in names:
            self.refuse("`<meta http-equiv>` is refused: the platform sends the page's headers")
        if tag in ("svg", "math"):
            self._foreign += 1
        if tag == "script" and self._foreign:
            self.refuse("a `<script>` inside `<svg>` or `<math>` is refused: put it outside")
        if tag in _TEXT_ELEMENTS:
            self._inside, self._content = tag, []
            self._inline = tag == "script" and "src" not in names

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _TEXT_ELEMENTS and not self._foreign:
            self.refuse(f"`<{tag}/>` does not close in HTML: write `<{tag}></{tag}>`")
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def _attribute(self, tag: str, name: str, value: str) -> None:
        compact = _CONTROLS.sub("", value).lower()
        if name.startswith("on"):
            self.refuse(f"`{name}` on `<{tag}>` is refused: add the listener from a script")
        if "javascript:" in compact:
            self.refuse(f"a `javascript:` address is refused (`{name}` of `<{tag}>`)")
        if name == "srcdoc":
            self.refuse(f"`srcdoc` is refused (`<{tag}>`)")
        if name == "formaction" or (tag == "form" and name == "action"):
            self.refuse(f"`{name}` on `<{tag}>` is refused: a form of a page is sent by its script")
        if tag == "script" and name == "src":
            if _LIBRARY.fullmatch(value):
                self.libraries.add(value)
            else:
                self.refuse(f"a script is inline or comes from `/libs/…`, not from `{value[:80]}`")
        elif name in _ADDRESS_ATTRIBUTES:
            parts = value.split(",") if name == "srcset" else [value]
            if any(_FOREIGN.match(_CONTROLS.sub("", part).lower()) for part in parts):
                self.refuse(f"`{name}` of `<{tag}>` names another host: ship what the page shows with it")

    def handle_data(self, data: str) -> None:
        if self._inside is not None:
            self._content.append(data)
        elif len(data) > 1 and data[0] == "<" and data[1].isalpha():
            self.refuse(f"`{data[:60]}` is a tag that cannot be read")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("svg", "math") and self._foreign:
            self._foreign -= 1
        if tag != self._inside:
            return
        content = "".join(self._content)
        self._inside = None
        if tag == "script":
            if "<!--" in content:
                self.refuse("`<!--` inside a script changes where a browser ends it: write `<\\!--`")
            if self._inline and content:
                digest = hashlib.sha256(content.encode("utf-8")).digest()
                self.hashes.append(base64.b64encode(digest).decode("ascii"))
        elif _MARKUP.search(content):
            self.refuse(f"`<{tag}>` holds markup: a browser may read it as elements")

    def finish(self) -> None:
        self.close()
        if self._inside is not None:
            self.refuse(f"`<{self._inside}>` is not closed")


def read_page(root: Path, ref: str) -> Page:
    """A custom page (ADR 0391 point 5): at most 512 KiB of UTF-8, and nothing that reaches out or runs from
    an attribute; `AppFileError` otherwise. Line ends are made `\\n` before anything is hashed, as a browser
    does: serve the file's bytes and these digests name its scripts."""
    try:
        text = _bytes_of(root, ref, MAX_PAGE_BYTES).decode("utf-8")
    except UnicodeDecodeError:
        raise AppFileError([f"{ref}: the page is not UTF-8"]) from None
    text = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    problems = [f"{ref}: the page {why}" for pattern, why in _AMBIGUOUS if pattern.search(text)]
    for found in _FORBIDDEN.finditer(text):
        line = text.count("\n", 0, found.start()) + 1
        problems.append(
            f"{ref}:line {line}: `<{found.group(1).lower()}>` is refused, even inside a script or a comment"
        )
    reader = _PageReader(ref)
    try:
        reader.feed(text)
        reader.finish()
    except (AssertionError, ValueError, RecursionError) as exc:
        problems.append(f"{ref}: the page is not readable HTML ({exc.__class__.__name__})")
    problems.extend(reader.problems)
    if problems:
        raise AppFileError(problems[:30])
    return Page(tuple(reader.hashes), tuple(sorted(reader.libraries)))


# -- the template's workflows ----------------------------------------------------------------------------


def template_workflows(plugin: Plugin, root: Path, template: str) -> dict[str, Workflow] | None:
    """The workflows a project made from the plugin's template `template` is born with, by name; `None` when
    the plugin ships no template of that name. `AppFileError` when one of them cannot be read."""
    for folder in plugin.manifest["contents"].get("templates", []):
        try:
            manifest = read_app(root, f"{folder}/manifest.yaml")
        except AppFileError:
            continue  # the template's own checks say why
        if not Draft202012Validator(load_schema("template.schema.json")).is_valid(manifest):
            continue  # likewise
        if manifest["metadata"]["name"] != template:
            continue
        defaults = manifest.get("defaults") or {}
        refs = defaults.get("workflows") or ([defaults["workflow"]] if defaults.get("workflow") else [])
        found: dict[str, Workflow] = {}
        problems: list[str] = []
        for ref in refs:
            try:
                workflow = workflow_of(root, folder, str(ref))
            except AppFileError as exc:
                problems.extend(exc.problems)
                continue
            found.setdefault(workflow.metadata.name, workflow)
        if problems:
            raise AppFileError(problems)
        return found
    return None


def _template_defaults(plugin: Plugin, root: Path, template: str) -> Mapping[str, Any]:
    """`defaults` of the plugin's template `template`; empty when it cannot be read (said elsewhere)."""
    for folder in plugin.manifest["contents"].get("templates", []):
        try:
            manifest = read_app(root, f"{folder}/manifest.yaml")
        except AppFileError:
            continue
        if isinstance(manifest, dict) and (manifest.get("metadata") or {}).get("name") == template:
            return manifest.get("defaults") or {}
    return {}


def workflow_of(root: Path, folder: str, ref: str) -> Workflow:
    """The workflow `ref` of the template in `folder`, as a project made from it gets it; `AppFileError`."""
    where = f"{folder}/{ref.removeprefix('./')}"
    try:
        if ref.startswith("template:"):
            where = ref
            text = template_yaml(ref.removeprefix("template:").partition("@")[0])
        else:
            try:
                inside(inside(root, folder), ref)
            except PathOutsideError:
                raise AppFileError([f"{ref}: goes outside the template's folder, {folder}"]) from None
            text = _text_of(root, where)
        workflow, report = parse_workflow(text, strict=False, recorded=True)
    except ValidationError as exc:
        raise AppFileError([f"{where}: {i.message} ({i.path or '/'})" for i in exc.issues]) from None
    except (OSError, UnicodeDecodeError, RecursionError) as exc:
        raise AppFileError([f"{where}: cannot be read ({exc.__class__.__name__})"]) from None
    if errors := deployment_issues(workflow, report)[1]:
        raise AppFileError([f"{where}: {i.message} ({i.path or '/'})" for i in errors])
    return workflow


# -- what a workflow says --------------------------------------------------------------------------------


def _inputs(wf: Workflow) -> dict[str, Any]:
    return dict((wf.metadata.inputs or {}).get("properties") or {})


def _required_inputs(wf: Workflow) -> list[str]:
    return [str(name) for name in (wf.metadata.inputs or {}).get("required") or []]


def _outputs(wf: Workflow) -> set[str]:
    found = {name for t in wf.transitions for name in t.written_outputs()}
    for actor in wf.actors.values():
        if isinstance(actor, DecisionActor):
            found.update(actor.outputs)
    return found


def _is_human(wf: Workflow, transition: Transition) -> bool:
    return isinstance(wf.actor_of(transition), HumanActor)


def _listed(names: Iterable[str]) -> str:
    found = sorted(names)
    return ", ".join(f"`{n}`" for n in found) if found else "none"


def _no_field(wf: Workflow, name: str) -> str:
    if not _inputs(wf):
        return (
            f"workflow `{wf.metadata.name}` declares no `metadata.inputs`, so it has no field: declare "
            f"`{name}` under `metadata.inputs.properties`"
        )
    return f"`{name}` is not an input of workflow `{wf.metadata.name}` (it has {_listed(_inputs(wf))})"


def _items(holder: Any, key: str) -> list[Any]:
    """The list `holder[key]` of a document nothing has checked yet; empty when it is not one."""
    found = holder.get(key) if isinstance(holder, dict) else None
    return found if isinstance(found, list) else []


def _names_read(value: Any, root: str) -> set[str] | None:
    """The names read as `<root>.<name>` by the Jinja strings of `value`; `None` when `root` is read whole."""
    if isinstance(value, dict | list):
        found: set[str] = set()
        for item in value.values() if isinstance(value, dict) else value:
            names = _names_read(item, root)
            if names is None:
                return None
            found |= names
        return found
    if not isinstance(value, str) or root not in value:
        return set()
    try:
        tree = SandboxedEnvironment().parse(value)
    except (TemplateSyntaxError, RecursionError):
        return set()
    found, named = set(), 0
    for attribute in tree.find_all(nodes.Getattr):
        if isinstance(attribute.node, nodes.Name) and attribute.node.name == root:
            found.add(attribute.attr)
            named += 1
    for item in tree.find_all(nodes.Getitem):
        of_root = isinstance(item.node, nodes.Name) and item.node.name == root
        if of_root and isinstance(item.arg, nodes.Const) and isinstance(item.arg.value, str):
            found.add(item.arg.value)
            named += 1
    whole = sum(1 for node in tree.find_all(nodes.Name) if node.name == root) > named
    return None if whole else found


# -- the meaning -----------------------------------------------------------------------------------------


class _Check:
    def __init__(
        self,
        doc: dict[str, Any],
        ref: str,
        plugin: Plugin,
        workflows: dict[str, Workflow],
        problems: list[str],
    ) -> None:
        self.doc, self.ref, self.plugin, self.workflows = doc, ref, plugin, workflows
        self.problems = problems
        self.warnings: list[str] = []
        self.screens = {str(s["id"]) for s in doc["screens"]}

    def error(self, where: str, what: str) -> None:
        self.problems.append(f"{self.ref}:{where}: {what}")

    def warn(self, where: str, what: str) -> None:
        line = f"{self.ref}:{where}: {what}"
        if line not in self.warnings:
            self.warnings.append(line)

    def workflow(self, where: str, name: str) -> Workflow | None:
        found = self.workflows.get(name)
        if found is None:
            self.error(
                where,
                f"`{name}` is not a workflow of template `{self.doc['template']}` "
                f"(it has {_listed(self.workflows)})",
            )
        return found

    def value(self, where: str, wf: Workflow, reference: str) -> None:
        """One `fields.x`, `outputs.x` or `item.x` that a block reads."""
        if not _REFERENCE.fullmatch(reference):
            self.error(where, f"`{reference}` is not `fields.<name>`, `outputs.<name>` or `item.<name>`")
            return
        kind, _, name = reference.partition(".")
        if kind == "fields" and name not in _inputs(wf):
            self.error(where, f"`{reference}`: {_no_field(wf, name)}")
        elif kind == "outputs" and name not in _outputs(wf):
            self.error(
                where,
                f"`{reference}`: no step of workflow `{wf.metadata.name}` writes the output `{name}` "
                f"(they write {_listed(_outputs(wf))})",
            )

    def state(self, where: str, wf: Workflow, state: str) -> None:
        if state not in wf.states:
            self.error(
                where,
                f"`{state}` is not a state of workflow `{wf.metadata.name}` (it has {_listed(wf.states)})",
            )

    # ── screens and blocks ──

    def screens_and_blocks(self) -> None:
        seen: set[str] = set()
        roles = self.doc["roles"]
        for screen in self.doc["screens"]:
            where = f"screens/{screen['id']}"
            if screen["id"] in seen:
                self.error(where, f"the screen id `{screen['id']}` is used twice: give each its own")
            seen.add(screen["id"])
            for role in screen.get("roles", []):
                if role not in roles:
                    self.error(f"{where}/roles", f"`{role}` is not a role of the app ({_listed(roles)})")
            blocks: set[str] = set()
            for block in screen["blocks"]:
                at = f"{where}/blocks/{block['id']}"
                if block["id"] in blocks:
                    self.error(at, f"the block id `{block['id']}` is used twice in this screen")
                blocks.add(block["id"])
                self.block(at, screen, block)
        for role in roles:
            if not any(s.get("tab", True) and role in s.get("roles", roles) for s in self.doc["screens"]):
                self.error(f"roles/{role}", f"the role `{role}` has no tab: it would open an empty app")

    def block(self, where: str, screen: dict[str, Any], block: dict[str, Any]) -> None:
        kind = block["type"]
        for key in block:
            if key not in _COMMON_KEYS and key not in BLOCK_KEYS[kind]:
                takers = _listed(t for t, keys in BLOCK_KEYS.items() if key in keys)
                self.error(where, f"`{key}` is not taken by a `{kind}` block; it belongs to {takers}")
        missing = [key for key in _REQUIRED_KEYS[kind] if key not in block]
        if missing:
            self.error(where, f"a `{kind}` block needs {_listed(missing)}")
            return
        opens = block.get("opens")
        if opens is not None and "opens" in BLOCK_KEYS[kind] and opens not in self.screens:
            self.error(f"{where}/opens", f"`{opens}` is not a screen of the app ({_listed(self.screens)})")
        if kind == "text":
            self.words(where, block["text"])
        elif kind == "conversation":
            if block["assistant"] not in self.plugin.assistants:
                self.error(
                    f"{where}/assistant",
                    f"`{block['assistant']}` is not an assistant of this plugin "
                    f"(`contents.assistants` has {_listed(self.plugin.assistants)})",
                )
        elif kind == "start":
            self.start(f"{where}/start", block["start"])
        else:
            self.items(where, screen, block)

    def words(self, where: str, text: str) -> None:
        properties = (self.doc.get("settings") or {}).get("properties")
        declared = properties if isinstance(properties, dict) else {}
        for name in re.findall(r"\{settings\.([^{}]*)\}", text):
            if name not in declared:
                self.error(
                    f"{where}/text",
                    f"`{{settings.{name}}}`: `settings` declares no `{name}` (it has {_listed(declared)})",
                )

    def items(self, where: str, screen: dict[str, Any], block: dict[str, Any]) -> None:
        """A block that shows work items: `total`, `decisions`, `list`, `agenda`."""
        source = block["source"]
        wf = self.workflow(f"{where}/source/workflow", source["workflow"])
        if wf is None:
            return
        for state in source.get("states", []):
            self.state(f"{where}/source/states", wf, state)
        for index, condition in enumerate(source.get("where", [])):
            at = f"{where}/source/where/{index}"
            self.value(at, wf, condition["field"])
            if (condition["is"] == "equals") != ("value" in condition):
                self.error(at, f"`value` goes with `is: equals`, and with it only (`{condition['field']}`)")
        if "sort" in source:
            self.value(f"{where}/source/sort/by", wf, source["sort"]["by"])
        if block["type"] == "total":
            total = block["value"]
            if "sum" in total:
                self.value(f"{where}/value/sum", wf, total["sum"])
            elif not total["count"]:
                self.error(f"{where}/value", "`count: false` adds up a value: say which in `sum`")
            return
        if block["type"] == "agenda":
            self.value(f"{where}/date", wf, block["date"])
        self.card(f"{where}/card", wf, block["card"])
        if block["type"] == "decisions":
            self.choices(where, screen, block, wf)

    def braces(self, where: str, text: str) -> None:
        if _REFERENCE.fullmatch(text.strip()):
            self.error(where, f"`{text}` would be shown as these very words: write `{{{text.strip()}}}`")

    def defaults(self, where: str, properties: Mapping[str, Any], names: Iterable[str]) -> None:
        """A `default` is given to the person, then sent, as it is written."""
        for name in names:
            declared = properties.get(name)
            default = declared.get("default") if isinstance(declared, dict) else None
            if isinstance(default, str) and _IN_WORDS.search(default):
                self.error(
                    where,
                    f"the `default` of `{name}` is not filled: its braces would be shown and sent as they "
                    "are. In a choice, write the text with `edit: [{ field: "
                    f'{name}, write: "Hello {{fields.x}}" }}]`',
                )

    def card(self, where: str, wf: Workflow, card: dict[str, Any]) -> None:
        for key in ("title", "subtitle"):
            self.braces(f"{where}/{key}", card.get(key, ""))
            for reference in _BRACES.findall(card.get(key, "")):
                self.value(f"{where}/{key}", wf, reference)
        for key in ("amount", "date", "text", "phone", "email"):
            if key in card:
                self.value(f"{where}/{key}", wf, card[key])
        for index, line in enumerate(card.get("lines", [])):
            self.value(f"{where}/lines/{index}", wf, line["value"])
        for name in card.get("documents", []):
            self.value(f"{where}/documents", wf, f"outputs.{name}")
        for badge in card.get("badges", []):
            self.state(f"{where}/badges", wf, badge["state"])

    def choices(self, where: str, screen: dict[str, Any], block: dict[str, Any], wf: Workflow) -> None:
        by_id = {t.id: t for t in wf.transitions if t.id}
        states = block["source"].get("states") or list(wf.states)
        roles = self.doc["roles"]
        groups = {
            group
            for role in screen.get("roles", roles)
            for group in (roles.get(role) or {}).get("answers_for", [])
        }
        seen: set[str] = set()
        for choice in block["choices"]:
            at = f"{where}/choices/{choice['id']}"
            if choice["id"] in seen:
                self.error(at, f"the choice id `{choice['id']}` is used twice in this block")
            seen.add(choice["id"])
            edited = [e["field"] for e in choice.get("edit", [])]
            for entry in choice.get("edit", []):
                spot = f"{at}/edit/{entry['field']}"
                if "from" in entry:
                    self.value(spot, wf, entry["from"])
                if "write" not in entry:
                    continue
                if "from" in entry:
                    self.error(spot, "`from` and `write` both fill it: keep one")
                if "{{" in entry["write"]:
                    self.error(spot, "one brace on each side in `write`: `{fields.x}`")
                    continue
                for reference in _BRACES.findall(entry["write"]):
                    self.value(spot, wf, reference)
                if block.get("all_at_once") and choice is block["choices"][0]:
                    self.error(
                        spot,
                        "`all_at_once` takes this choice without opening each form: nobody would have read "
                        "what `write` says. Take one of the two out",
                    )
            name = choice["transition"]
            transition = by_id.get(name)
            if transition is None:
                self.error(
                    at,
                    f"`{name}` is not a transition of workflow `{wf.metadata.name}` "
                    f"(it has {_listed(str(i) for i in by_id)})",
                )
                continue
            actor = wf.actor_of(transition)
            if not isinstance(actor, HumanActor):
                self.error(at, f"`{name}` is not a person's: a choice takes a transition `by` a human actor")
                continue
            if transition.from_ not in states:
                self.error(
                    at,
                    f"`{name}` leaves `{transition.from_}`, which the block does not show "
                    f"(its states: {_listed(states)}): nobody could take it",
                )
            if actor.user is None and actor.group not in groups:
                self.error(
                    at,
                    f"`{name}` is answered by the group `{actor.group}`, which no role that opens screen "
                    f"`{screen['id']}` answers for: nobody could take it. Add it to a role's `answers_for`",
                )
            self.form(at, transition, edited)

    def form(self, where: str, transition: Transition, edited: list[str]) -> None:
        """What would fail at the first tap: the completion validates the whole form of the task."""
        task = transition.task
        form = task.form if task is not None else {}
        properties = form.get("properties") or {}
        self.defaults(where, properties, properties)
        for name in edited:
            if name not in properties:
                self.error(
                    f"{where}/edit/{name}",
                    f"`{name}` is not a field of the form of `{transition.key}` "
                    f"(its form has {_listed(properties)}): nothing else can be changed",
                )
        for name in form.get("required") or []:
            declared = properties.get(name)
            if name not in edited and not (isinstance(declared, dict) and "default" in declared):
                self.error(
                    where,
                    f"the form of `{transition.key}` requires `{name}`: put it in `edit`, or give it a "
                    "`default` in the form",
                )
        if task is not None and task.attest:
            self.error(
                where,
                f"`{transition.key}` asks the person to attest, which an app cannot do: take `attest` "
                "out of the task, or leave this decision to the console",
            )

    def answered(self) -> None:
        """A step of a workflow people decide in the app that no role answers waits in the console."""
        roles = self.doc["roles"]
        groups = {g for role in roles.values() for g in role.get("answers_for", [])}
        actors = {
            g
            for wf in self.workflows.values()
            for a in wf.actors.values()
            if isinstance(a, HumanActor) and (g := a.group)
        }
        for name, role in roles.items():
            for group in role.get("answers_for", []):
                if group not in actors:
                    self.error(
                        f"roles/{name}/answers_for",
                        f"`{group}` is the group of no human actor of the template's workflows "
                        f"(they name {_listed(actors)})",
                    )
        for screen in self.doc["screens"]:
            for block in screen["blocks"]:
                if block["type"] != "decisions" or "source" not in block:
                    continue
                wf = self.workflows.get(block["source"]["workflow"])
                for transition in wf.transitions if wf is not None else []:
                    actor = wf.actor_of(transition) if wf is not None else None
                    if isinstance(actor, HumanActor) and actor.group not in groups:
                        self.warn(
                            f"screens/{screen['id']}/blocks/{block['id']}",
                            f"no role answers for the actor `{transition.by}` of workflow "
                            f"`{block['source']['workflow']}`: its steps wait in your console",
                        )

    # ── start and phone ──

    def start(self, where: str, start: dict[str, Any]) -> None:
        wf = self.workflow(f"{where}/workflow", start["workflow"])
        if wf is None:
            return
        fields = start.get("fields", [])
        for name in [*fields, *([start["dictate"]] if "dictate" in start else [])]:
            if name not in _inputs(wf):
                self.error(f"{where}/fields", _no_field(wf, name))
        for name in _required_inputs(wf):
            if name not in fields:
                self.error(
                    f"{where}/fields",
                    f"workflow `{wf.metadata.name}` requires `{name}`: add it to `fields`, or the form "
                    "can never be sent",
                )
        entered = {*fields, *([start["dictate"]] if "dictate" in start else [])}
        self.defaults(f"{where}/fields", (wf.metadata.inputs or {}).get("properties") or {}, sorted(entered))
        self.braces(f"{where}/title", start.get("title", ""))
        for reference in _BRACES.findall(start.get("title", "")):
            if not (reference.startswith("fields.") and reference[7:] in entered):
                self.error(
                    f"{where}/title",
                    f"`{{{reference}}}` has no value when the form is sent: name a field of `fields`",
                )
        photos = start.get("photos", 0)
        taken = wf.metadata.attachments
        name = wf.metadata.name
        if photos and (taken is None or not {"jpeg", "png"} <= set(taken.accept)):
            self.error(
                f"{where}/photos",
                f"`photos: {photos}`: workflow `{name}` must take `jpeg` and `png` in "
                "`metadata.attachments.accept`",
            )
        elif taken is not None and photos and taken.max < photos:
            self.error(
                f"{where}/photos",
                f"`photos: {photos}`: workflow `{name}` takes {taken.max} files at most "
                "(`metadata.attachments.max`)",
            )
        if taken is not None and taken.min > photos:
            self.error(
                f"{where}/photos",
                f"`photos: {photos}`: workflow `{name}` cannot start with fewer than {taken.min} files "
                "(`metadata.attachments.min`)",
            )

    def phone(self) -> None:
        phone = self.doc.get("phone") or {}
        for kind in ("messages", "missed_calls"):
            event = phone.get(kind)
            if event is None:
                continue
            where = f"phone/{kind}"
            wf = self.workflow(f"{where}/workflow", event["workflow"])
            if wf is None:
                continue
            for name, given in event["fields"].items():
                if name not in _inputs(wf):
                    self.error(f"{where}/fields/{name}", _no_field(wf, name))
                if kind == "missed_calls" and given == "text":
                    self.error(f"{where}/fields/{name}", f"a missed call has no `text` to put in `{name}`")
            for name in _required_inputs(wf):
                if name not in event["fields"]:
                    self.error(
                        f"{where}/fields",
                        f"workflow `{wf.metadata.name}` requires `{name}`, which the phone is not told "
                        "to give: no work item would open",
                    )
            if wf.metadata.attachments is not None and wf.metadata.attachments.min:
                self.error(where, f"workflow `{wf.metadata.name}` needs files, which a phone does not give")

    # ── what leaves ──

    def connectors(self) -> None:
        seen: set[str] = set()
        for need in (self.doc.get("needs") or {}).get("connectors", []):
            where = f"needs/connectors/{need['name']}"
            if need["name"] in seen:
                self.error(where, f"the connector `{need['name']}` is declared twice")
            seen.add(need["name"])
            if ("server" in need) == ("profile" in need):
                self.error(where, f"`{need['name']}` names a `server` or a `profile`, one of the two")
            self.as_person(where, need)

    def as_person(self, where: str, need: dict[str, Any]) -> None:
        """What a need says of the account it is met with (ADR 0401)."""
        if need.get("as") != "person":
            if "unshown" in need:
                self.error(f"{where}/unshown", "`unshown` is for a need `as: person`")
            if "reads" in need and not app_personal.is_personal(self.doc):
                why = "`reads` is for a need `as: person`, or for the other needs of a personal app"
                self.error(f"{where}/reads", why)
        writes = set(need.get("operations", []))
        for operation in sorted(writes & set(need.get("reads", []))):
            self.error(f"{where}/reads", f"`{operation}` is a write of `operations`: it is not a read")
        for operation in need.get("unshown") or {}:
            if operation not in writes:
                self.error(f"{where}/unshown", f"`{operation}` is not in the `operations` of this need")

    def one_person(self, root: Path) -> None:
        """A personal app has one person, and nothing in it acts without them (ADR 0401)."""
        if not app_personal.is_personal(self.doc):
            return
        if len(self.doc["roles"]) != 1:
            self.error("roles", "an app with a need `as: person` has one person: declare one role")
        if "phone" in self.doc:
            self.error(
                "phone",
                "an app with a need `as: person` takes no `phone`: what a phone reports starts work "
                "nobody pressed for",
            )
        defaults = _template_defaults(self.plugin, root, self.doc["template"])
        for section in ("schedules", "triggers"):
            if defaults.get(section):
                self.error(
                    "template",
                    f"template `{self.doc['template']}` declares `defaults.{section}`: nobody is behind "
                    "such a start, and an app with a need `as: person` reads nothing without its person",
                )
        self.one_exit()
        if not any(b["type"] == "start" for s in self.doc["screens"] for b in s["blocks"]):
            self.warn(
                "screens",
                "no `start` block: the person's account is read only in work they started from the app",
            )

    def one_exit(self) -> None:
        """A personal app reaches the connectors it declares, and nothing else leaves it (ADR 0401)."""
        declared = app_personal.agreement(self.doc)
        for wf in self.workflows.values():
            for transition in wf.transitions:
                where = f"workflows/{wf.metadata.name}/transitions/{transition.key}"
                if transition.publish:
                    self.error(where, "`publish` shares an output: nothing of a personal app leaves it")
                for effect in transition.action.effects if transition.action else []:
                    dumped = effect.model_dump(by_alias=True, exclude_none=True)
                    for call in (dumped, dumped.get("compensate")):
                        if call is None:
                            continue
                        kind, with_ = call.get("effect"), call.get("with") or {}
                        if kind != CONNECTOR_EFFECT:
                            self.error(
                                where,
                                f"`{kind}`: a personal app plays `{CONNECTOR_EFFECT}` to the connectors "
                                "it declares, and no other effect",
                            )
                            continue
                        name, operation = str(with_.get("connector")), str(with_.get("operation"))
                        need = declared.get(name)
                        if need is None or operation not in (*need["reads"], *need["operations"]):
                            self.error(
                                where,
                                f"`{name}/{operation}` is not in the `reads` or `operations` of a need of "
                                "`needs.connectors`: a personal app calls what it declares, named literally",
                            )

    def what_leaves(self) -> None:
        """What a workflow sends right after a person's decision (ADR 0391 point 7). The wall is checked
        when the message would leave; here the partner learns early what would wait in the console."""
        needs = (self.doc.get("needs") or {}).get("connectors", [])
        operations = {(n["name"], op): n for n in needs for op in n.get("operations", [])}
        called: set[tuple[str, str]] = set()
        for wf in self.workflows.values():
            for transition in wf.transitions:
                for effect in transition.action.effects if transition.action else []:
                    where = f"workflow `{wf.metadata.name}`, transition `{transition.key}`"
                    if effect.effect == PHONE_EFFECT:
                        if not (self.doc.get("phone") or {}).get("sends"):
                            self.error("phone/sends", f"{where} sends `{PHONE_EFFECT}`: set `sends: true`")
                        self.leaves(wf, transition, PHONE_EFFECT, effect.with_)
                        continue
                    if effect.effect != CONNECTOR_EFFECT:
                        continue
                    pair = (str(effect.with_.get("connector")), str(effect.with_.get("operation")))
                    if "{" in "".join(pair):
                        self.warn(
                            "needs/connectors",
                            f"{where} chooses its connector or operation when it runs: whether it leaves "
                            "without a second approval cannot be told here",
                        )
                    elif pair in operations:
                        called.add(pair)
                        self.leaves(wf, transition, f"{pair[0]}/{pair[1]}", effect.with_, operations[pair])
                        if operations[pair].get("as") == "person":
                            self.all_shown(wf, transition, pair, operations[pair])
                    elif self.let_go_here(wf, transition):
                        self.warn(
                            "needs/connectors",
                            f"{where} calls `{pair[1]}` of `{pair[0]}` after a person's decision in the app, "
                            f"but `needs.connectors` does not name it: nobody is told to let it run, so the "
                            f"message waits for your approval. Add `{pair[1]}` to the `operations` of "
                            f"`{pair[0]}`",
                        )
        for pair, need in operations.items():
            where = f"needs/connectors/{pair[0]}/operations"
            if pair not in called:
                self.warn(where, f"no workflow of the template calls `{pair[1]}`")
            self.agents(where, need, pair[1])

    def let_go_here(self, wf: Workflow, transition: Transition) -> bool:
        """A choice of the app leads straight to this transition, whose action asks for no approval of its
        own."""
        if transition.action is None or transition.action.approval is not None:
            return False
        choices = {
            choice["transition"]
            for screen in self.doc["screens"]
            for block in screen["blocks"]
            if block["type"] == "decisions"
            and (block.get("source") or {}).get("workflow") == wf.metadata.name
            for choice in block.get("choices", [])
        }
        return any(t.to == transition.from_ and t.id in choices for t in wf.transitions)

    def agents(self, where: str, need: dict[str, Any], operation: str) -> None:
        """An operation an agent holds would be its to call: it is `after_person`, so it would wait."""
        profile = str(need.get("profile", "")).removeprefix("plugin:")
        for slug, doc in sorted(self.plugin.agents.items()):
            for entry in _items(doc["agent"].get("spec"), "mcp_servers"):
                if not isinstance(entry, dict):
                    continue
                same = entry.get("connector") == need["name"] or (
                    profile and str(entry.get("profile", "")).partition("@")[0] == profile
                )
                for tool in _items(entry, "tools") if same else []:
                    pattern = str(tool.get("name") if isinstance(tool, dict) else tool)
                    if fnmatchcase(operation, pattern):
                        self.error(
                            where,
                            f"the agent `{slug}` has `{operation}` among its tools (`{pattern}`): what a "
                            "person's gesture sends is called by the workflow only. Take it from the agent",
                        )

    def all_shown(
        self, wf: Workflow, transition: Transition, pair: tuple[str, str], need: dict[str, Any]
    ) -> None:
        """What a person's press sends with their own account was all shown to them (ADR 0401)."""
        assert transition.action is not None
        where = f"workflows/{wf.metadata.name}/transitions/{transition.key}"
        unshown = app_personal.unshown_of(need, pair[1])
        people = {t.id for t in wf.transitions if t.to == transition.from_ and _is_human(wf, t)}
        offered = [
            (block, choice)
            for screen in self.doc["screens"]
            for block in screen["blocks"]
            if block["type"] == "decisions"
            and (block.get("source") or {}).get("workflow") == wf.metadata.name
            for choice in block.get("choices", [])
            if choice["transition"] in people
        ]
        for effect in transition.action.effects:
            call = effect.model_dump(by_alias=True, exclude_none=True)
            declared = call.get("with") or {}
            if (declared.get("connector"), declared.get("operation")) != pair:
                continue
            shown, _hidden, problems = app_personal.read_call(
                call,
                transition.action.params,
                unshown=unshown,
                platform=app_personal.PLATFORM_ARGUMENTS,
            )
            for problem in problems:
                self.error(where, f"`{pair[0]}/{pair[1]}` is sent with the person's account: {problem}")
            for block, choice in offered:
                for name in sorted(shown - app_personal.shown_fields(block, choice)):
                    self.error(
                        where,
                        f"`{pair[0]}/{pair[1]}` sends `fields.{name}`, which the card of the choice "
                        f"`{choice['id']}` neither shows nor edits: the person would send what they "
                        "did not see",
                    )

    def leaves(
        self,
        wf: Workflow,
        transition: Transition,
        what: str,
        arguments: dict[str, Any],
        need: Mapping[str, Any] | None = None,
    ) -> None:
        state = transition.from_
        where = f"workflows/{wf.metadata.name}/transitions/{transition.key}"
        people = [t for t in wf.transitions if t.to == state and _is_human(wf, t)]
        if not people:
            self.error(
                where,
                f"`{what}` would never leave by itself: no person's decision leads to `{state}`. Make a "
                "human transition lead there, or every message waits for your approval",
            )
            return
        if transition.action is not None and transition.action.approval is not None:
            self.error(
                where,
                f"`{what}` has an `approval` of its own: after the person's decision it would still wait. "
                "Take the `approval` out",
            )
        back = people[0].from_
        for way in self.other_ways(wf, state):
            self.warn(
                where,
                f"{way}, `{transition.key}` is reached without a decision: the message waits for your "
                f"approval. Send it back to `{back}` instead",
            )
        if need is not None and need.get("as") == "person":
            return  # `all_shown` refuses what this would warn of
        self.unseen(wf, transition, what, arguments, people, where)

    def other_ways(self, wf: Workflow, state: str) -> Iterator[str]:
        """The ways into `state` that are not a person's decision."""
        if wf.initial_state == state:
            yield f"as the first state of the workflow (`{state}`)"
        for t in wf.transitions:
            if t.to == state and not _is_human(wf, t):
                yield f"after `{t.key}` (by `{t.by}`)"
            for key, retry in (("on_fail", t.on_fail), ("on_changes_requested", t.on_changes_requested)):
                if retry is not None and retry.to == state:
                    yield f"after a failed `{t.key}` (`{key}.to`)"
                if retry is not None and retry.escalate_to == state:
                    yield f"when `{t.key}` escalates (`{key}.escalate_to`)"
            if t.on_reject == state:
                yield f"when `{t.key}` is rejected or times out (`on_reject`)"
        defaults = wf.defaults
        if defaults is not None and defaults.from_any_agent_state is not None:
            for key, target in defaults.from_any_agent_state.model_dump().items():
                if target == state:
                    yield f"through `defaults.from_any_agent_state.{key}`"
        if defaults is not None and defaults.needs_human and defaults.needs_human.on_abandon == state:
            yield "through `defaults.needs_human.on_abandon`"
        if wf.budget is not None and wf.budget.on_exceeded == state:
            yield "through `budget.on_exceeded`"
        for group in wf.parallel or []:
            if group.join == state:
                yield "when steps started together meet there (`parallel.join`)"

    def unseen(
        self,
        wf: Workflow,
        transition: Transition,
        what: str,
        arguments: dict[str, Any],
        people: list[Transition],
        where: str,
    ) -> None:
        """What is sent reads a value the card did not show: the person would let go what they did not see."""
        assert transition.action is not None
        params = transition.action.params
        used = _names_read(arguments, "params")
        sent = list(params.values()) if used is None else [params[n] for n in sorted(used) if n in params]
        read = {
            f"{root}.{name}"
            for root in ("fields", "outputs")
            for name in _names_read([arguments, sent], root) or ()
        }
        for person in people:
            shown: list[set[str]] = []
            for screen in self.doc["screens"]:
                for block in screen["blocks"]:
                    if block["type"] != "decisions" or "card" not in block or "source" not in block:
                        continue
                    if block["source"]["workflow"] != wf.metadata.name:
                        continue
                    for choice in block.get("choices", []):
                        if choice["transition"] != person.id:
                            continue
                        refs = app_personal.card_references(block["card"])
                        for entry in choice.get("edit", []):
                            refs |= {f"fields.{entry['field']}", entry.get("from", "")}
                        shown.append(refs)
            if not shown:
                self.warn(
                    where,
                    f"no `decisions` block offers `{person.key}`, which lets `{what}` leave: it is "
                    "decided in your console",
                )
            for refs in shown:
                for reference in sorted(read - refs):
                    self.warn(
                        where,
                        f"`{what}` reads `{reference}`, which the card of `{person.key}` does not show: "
                        "the person would let go what they did not see",
                    )


def _schema_problems(doc: Any, ref: str) -> list[str]:
    validator = Draft202012Validator(load_schema("app.schema.json"))
    found = []
    for error in sorted(validator.iter_errors(doc), key=lambda e: [str(p) for p in e.absolute_path]):
        at = "/".join(str(p) for p in error.absolute_path)
        message = error.message if len(error.message) <= 300 else f"{error.message[:300]}…"
        found.append(f"{ref}{':' + at if at else ''}: {message}")
    return found[:30]


def check(doc: Any, ref: str, plugin: Plugin, root: Path, problems: list[str]) -> list[str]:
    """Checks the app `doc`, read from `ref`: its schema first, then its meaning against the plugin it ships
    in. Every refusal is added to `problems`; the warnings are returned."""
    if found := _schema_problems(doc, ref):
        problems.extend(found)
        return []
    metadata = doc["metadata"]
    if "icon" in metadata:
        try:
            read_icon(root, metadata["icon"])
        except AppFileError as exc:
            problems.extend(f"{ref}:metadata/icon: {p}" for p in exc.problems)
    for screen in doc["screens"]:
        if "page" in screen:
            try:
                read_page(root, screen["page"])
            except AppFileError as exc:
                problems.extend(f"{ref}:screens/{screen['id']}/page: {p}" for p in exc.problems)
    settings = doc.get("settings")
    if settings is not None:
        try:
            Draft202012Validator.check_schema(settings)
        except (SchemaError, RecursionError) as exc:
            problems.append(f"{ref}:settings: not a valid JSON Schema ({str(exc).splitlines()[0][:200]})")
        if settings.get("type") != "object":
            problems.append(f"{ref}:settings: describes an object (`type: object`)")
        problems.extend(
            f"{ref}:settings/{where}: a setting is stored in clear and given to the steps, so it holds no "
            "secret: ask for it as a connector's secret (a `needs.connectors` entry, whose connector the "
            "partner sets up with its secret, sealed)"
            for where in secret_places(settings)
        )
    try:
        workflows = template_workflows(plugin, root, doc["template"])
    except AppFileError as exc:
        problems.extend(f"{ref}:template: {p}" for p in exc.problems)
        return []
    if workflows is None:
        problems.append(f"{ref}:template: `{doc['template']}` is not a template of this plugin")
        return []
    if not workflows:
        problems.append(f"{ref}:template: `{doc['template']}` ships no workflow (`defaults.workflows`)")
        return []
    checking = _Check(doc, ref, plugin, workflows, problems)
    checking.connectors()
    checking.one_person(root)
    checking.screens_and_blocks()
    checking.answered()
    checking.phone()
    checking.what_leaves()
    return checking.warnings


__all__ = [
    "BLOCK_KEYS",
    "MAX_ICON_BYTES",
    "MAX_PAGE_BYTES",
    "PHONE_EFFECT",
    "AppFileError",
    "Icon",
    "Page",
    "check",
    "named_files",
    "read_app",
    "read_icon",
    "read_page",
    "template_workflows",
    "workflow_of",
]

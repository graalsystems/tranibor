# SPDX-License-Identifier: Apache-2.0
"""An agent imported from a repository or an upload (ADR 0260, S91-20): read the pinned bytes, detect
what they hold, say what each item needs, and compute the digest a person's preview is bound to.

Nothing here touches the network or the database: the router fetches (behind `SourceFetcher`), this
module reads. Five shapes are detected; only the **declarative agent** can be applied by one
administrator (ADR 0260 point 5), the others are listed with the gate they would meet."""

from __future__ import annotations

import hashlib
import io
import json
import posixpath
import re
import shlex
import tarfile
import zipfile
from dataclasses import dataclass, field
from typing import Any, Literal

import yaml

from .skill_gate import assess
from .skill_sources import (
    SourceRefused,
    SourceUnavailable,
    _members,
    detect_licence,
    folder,
    read_tarball,
)

Shape = Literal["declarative_agent", "plugin", "a2a_card", "hosted_sources", "skill"]
Gate = Literal["one_administrator", "second_person"]

#: A file read to detect a shape is at most this large; a bigger one is not a definition.
MAX_DOCUMENT = 256 * 1024
#: The documents read from one repository, all together.
MAX_DOCUMENTS = 200
KIND = "AgentExport"
API_VERSION = "tranibor/v1"
CARD_PATHS = (".well-known/agent-card.json", ".well-known/agent.json", "agent-card.json")
HOSTED_MANIFESTS = ("hosted.yaml", "hosted.yml")
_AGENT_FILE = re.compile(r"(^|/)agents/[^/]+\.(ya?ml|json)$")
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
#: What an export computes: a file cannot declare it (ADR 0260 point 4).
COMPUTED = ("cannot_do", "what_it_cannot_do", "autonomy", "origins", "access", "provenance")


@dataclass
class ImportItem:
    shape: Shape
    path: str
    name: str | None
    gate: Gate
    #: why the gate is what it is, one line
    why: str
    #: what the item brings that this organisation has not seen, or that stays closed
    notes: list[str] = field(default_factory=list)
    #: what refuses the item, if anything does
    problem: str | None = None
    #: a declarative agent: the fields the importer reads (the declared parts only)
    declared: dict[str, Any] | None = None
    #: the digest of the bytes this item was read from
    content: str = ""
    #: the computed parts the document carried and the import ignored
    ignored: list[str] = field(default_factory=list)
    risk: str | None = None
    #: a skill: its files, the scripts among them and its licence (kept for the apply, never shown)
    files: dict[str, str] = field(default_factory=dict)
    executables: list[str] = field(default_factory=list)
    licence: str | None = None
    #: an A2A card: where the platform reads the live card (the card's own `url`)
    card_url: str | None = None
    #: hosted sources: the zip of the folder, built at the apply from the pinned commit (never shown)
    archive: bytes | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "shape": self.shape, "path": self.path, "name": self.name, "gate": self.gate, "why": self.why,
            "notes": self.notes, "problem": self.problem, "ignored": self.ignored, "risk": self.risk,
            "content": self.content,
        }  # fmt: skip


def sha256(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def preview_digest(items: list[ImportItem]) -> str:
    """What a preview is bound to: every item's shape, path, gate and content digest, in order."""
    canon = [
        [i.shape, i.path, i.gate, i.content, i.problem]
        for i in sorted(items, key=lambda i: (i.shape, i.path))
    ]
    return sha256(json.dumps(canon, separators=(",", ":")).encode())


# ───────────────────────────── reading a tree ─────────────────────────────


def read_documents(content: bytes, path: str) -> dict[str, bytes]:
    """The files of a tarball under `path` that can be a definition (`agents/*`, `plugin.yaml`, an A2A
    card, a hosted manifest): bounded, nothing extracted to disk, a link or a special file refused."""
    base = folder(path)
    try:
        archive = tarfile.open(fileobj=io.BytesIO(content), mode="r:*")  # noqa: SIM115 - closed below
    except (tarfile.TarError, EOFError, OSError) as error:
        raise SourceUnavailable("the repository tarball could not be read") from error
    found: dict[str, bytes] = {}
    with archive:
        for name, info in _members(archive):
            if base not in {"", name} and not name.startswith(base + "/"):
                continue
            relative = name[len(base) + 1 :] if base and name != base else name
            if not _wanted(relative):
                continue
            if not info.isfile():
                raise SourceRefused(f"`{name}` is a link or a special file: refused")
            if info.size > MAX_DOCUMENT:
                raise SourceRefused(f"`{name}` is larger than {MAX_DOCUMENT // 1024} KiB: not a definition")
            if len(found) >= MAX_DOCUMENTS:
                raise SourceRefused(f"more than {MAX_DOCUMENTS} definitions under this path")
            data = archive.extractfile(info)
            if data is not None:
                found[relative] = data.read()
    return found


def _wanted(relative: str) -> bool:
    base = posixpath.basename(relative)
    return bool(
        _AGENT_FILE.search(relative)
        or base == "plugin.yaml"
        or relative in CARD_PATHS
        or relative.endswith(CARD_PATHS)
        or base in HOSTED_MANIFESTS
    )


def _parse(relative: str, data: bytes) -> Any:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise SourceRefused(f"`{relative}` is not UTF-8 text") from error
    try:
        return json.loads(text) if relative.endswith(".json") else yaml.safe_load(text)
    except (ValueError, yaml.YAMLError) as error:
        raise SourceRefused(
            f"`{relative}` is not valid {'JSON' if relative.endswith('.json') else 'YAML'}"
        ) from error


# ───────────────────────────── detection ─────────────────────────────


def _mapping(value: Any) -> dict[str, Any]:
    """`value` when it is a mapping, else an empty one: a missing or malformed section reads as empty."""
    return value if isinstance(value, dict) else {}


def _text(value: Any, limit: int) -> str | None:
    return value[:limit] if isinstance(value, str) and value.strip() else None


def declared_agent(relative: str, data: bytes) -> ImportItem | None:
    """A declarative agent: an `AgentExport` document. Only the declared parts are read; what an
    export computes is named in `ignored` and dropped."""
    try:
        doc = _parse(relative, data)
    except SourceRefused as refusal:
        if _AGENT_FILE.search(relative):
            return ImportItem("declarative_agent", relative, None, "one_administrator", "a text definition",
                              problem=str(refusal), content=sha256(data))  # fmt: skip
        return None
    if not isinstance(doc, dict) or doc.get("kind") != KIND:
        return None
    item = ImportItem(
        "declarative_agent", relative, None, "one_administrator",
        "a definition is text: every tool is still granted by the organisation and the project (ADR 0127)",
        content=sha256(data),
    )  # fmt: skip
    if doc.get("apiVersion") != API_VERSION:
        item.problem = f"`apiVersion` must be `{API_VERSION}`"
        return item
    identity = _mapping(doc.get("identity"))
    purpose = _mapping(doc.get("purpose"))
    model = _mapping(doc.get("model"))
    slug = _text(identity.get("slug"), 63)
    item.name = slug
    if slug is None or not _SLUG.match(slug):
        item.problem = "`identity.slug` is missing or is not a slug"
        return item
    instructions = purpose.get("instructions")
    if not isinstance(instructions, str):
        item.problem = "`purpose.instructions` is missing"
        return item
    item.ignored = sorted(key for key in COMPUTED if key in doc or key in identity)
    tools: list[Any] = doc["tools"] if isinstance(doc.get("tools"), list) else []
    names: set[Any] = {
        t.get("name") if isinstance(t, dict) else t for t in tools if isinstance(t, str | dict)
    }
    named = sorted(names - {None})
    item.notes = [
        f"names the tool `{t}`: it stays closed until the organisation offers and grants it" for t in named
    ]
    limits = doc.get("limits") if isinstance(doc.get("limits"), dict) else None
    budget = doc.get("budget") if isinstance(doc.get("budget"), dict) else None
    item.declared = {
        "slug": slug,
        "display_name": _text(identity.get("display_name") or identity.get("name"), 200) or slug,
        "description": _text(purpose.get("description") or identity.get("description"), 2000),
        "spec": {
            k: v
            for k, v in {
                "instructions": instructions,
                "model": _text(model.get("requested") or model.get("name"), 200),
                "limits": limits,
                "budget": budget,
            }.items()
            if v is not None
        },
    }
    return item


def detect(
    documents: dict[str, bytes], skills: list[Any] | None = None, licences: dict[str, str] | None = None
) -> list[ImportItem]:
    """Every item the pinned documents hold, by shape. A file may name no shape and is then ignored."""
    items: list[ImportItem] = []
    for relative, data in sorted(documents.items()):
        base = posixpath.basename(relative)
        if base == "plugin.yaml":
            items.append(_plugin(relative, data))
        elif base in HOSTED_MANIFESTS:
            items.append(_hosted(relative, data))
        elif relative in CARD_PATHS or relative.endswith(CARD_PATHS):
            items.append(_card(relative, data))
        elif (item := declared_agent(relative, data)) is not None:
            items.append(item)
    for skill in skills or []:
        risk = None if skill.problem else assess(skill.files, executables=skill.executables).risk
        gate: Gate = "second_person" if risk == "high" else "one_administrator"
        items.append(
            ImportItem(
                "skill", skill.path or ".", skill.name, gate,
                "a `high` skill carries a script or a URL: the second person reads it (ADR 0050)"
                if gate == "second_person"
                else "a skill rated `low` or `medium` is read by agents, never run",
                problem=skill.problem, risk=risk,
                content=sha256(json.dumps(sorted(skill.files.items())).encode()),
                files=skill.files, executables=skill.executables,
                licence=None if skill.problem else detect_licence(skill.files, licences or {}),
            )
        )  # fmt: skip
    return items


def _plugin(relative: str, data: bytes) -> ImportItem:
    name = None
    try:
        doc = _parse(relative, data)
        name = _text(((doc or {}).get("metadata") or {}).get("name"), 64) if isinstance(doc, dict) else None
        servers = bool(isinstance(doc, dict) and ((doc.get("contents") or {}).get("servers")))
    except (SourceRefused, AttributeError):
        servers = True
    return ImportItem(
        "plugin", relative, name, "second_person",
        "a plugin from a git repository is not a release of an operator's source: it keeps the second "
        "person whoever's repository it is, and `approval.single` does not reach it (ADR 0260, ADR 0231)",
        notes=["brings a server" if servers else "brings no server"], content=sha256(data),
    )  # fmt: skip


HOSTED_RUNTIMES = ("python_3_12", "python_3_13", "python_3_14", "node_22", "dotnet_10")


def _hosted(relative: str, data: bytes) -> ImportItem:
    """A hosted agent's manifest (`hosted.yaml`): the folder it sits in is the source. It declares
    `entrypoint` (a command, as a string or a list), and may declare `slug`, `display_name`,
    `description`, `instructions` and `runtime`."""
    item = ImportItem(
        "hosted_sources", relative, None, "second_person",
        "hosted code runs in the run's pod and is built by the platform at publication (ADR 0080 §9); "
        "it reaches production through the agent's release gate",
        content=sha256(data),
    )  # fmt: skip
    try:
        doc = _parse(relative, data)
    except SourceRefused as refusal:
        item.problem = str(refusal)
        return item
    if not isinstance(doc, dict):
        item.problem = "the manifest is not a mapping"
        return item
    parent = posixpath.basename(posixpath.dirname(relative))
    slug = _text(doc.get("slug") or doc.get("name") or parent, 63)
    item.name = slug
    if slug is None or not _SLUG.match(slug):
        item.problem = "`slug` is missing, and the folder's name is not a slug"
        return item
    entry = doc.get("entrypoint") or doc.get("entry_point")
    command = shlex.split(entry) if isinstance(entry, str) else entry
    if not isinstance(command, list) or not command or not all(isinstance(c, str) and c for c in command):
        item.problem = "`entrypoint` is missing: the command that starts the agent"
        return item
    if command[0].endswith((".py", ".js")):
        command = ["python" if command[0].endswith(".py") else "node", *command]
    runtime = doc.get("runtime", "python_3_13")
    if runtime not in HOSTED_RUNTIMES:
        item.problem = f"`runtime` is one of {', '.join(HOSTED_RUNTIMES)}"
        return item
    item.declared = {
        "slug": slug,
        "display_name": _text(doc.get("display_name"), 200) or slug,
        "description": _text(doc.get("description"), 2000),
        "spec": {
            "instructions": _text(doc.get("instructions"), 20000) or "Answers through its hosted code.",
            "runtime_name": runtime,
            "entry_point": command,
        },
    }
    item.notes = ["brings code: the platform builds it, and it runs in the run's pod"]
    return item


def attach_sources(content: bytes, base: str, items: list[ImportItem]) -> None:
    """The zip of each hosted item's folder, from the tarball of the pinned commit: bounded, nothing
    extracted to disk, a link or a special file refuses the item."""
    from .hosted_sources import MAX_BYTES, MAX_ENTRIES

    hosted = [i for i in items if i.shape == "hosted_sources" and i.problem is None]
    if not hosted:
        return
    archive = tarfile.open(fileobj=io.BytesIO(content), mode="r:*")  # noqa: SIM115 - closed below
    with archive:
        members = _members(archive)
        for item in hosted:
            root = "/".join(p for p in (base, posixpath.dirname(item.path)) if p)
            buffer, total, count = io.BytesIO(), 0, 0
            with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as out:
                for name, info in sorted(members):
                    if root and not name.startswith(root + "/"):
                        continue
                    if not info.isfile():
                        item.problem = f"`{name}` is a link or a special file: refused"
                        break
                    data = archive.extractfile(info)
                    body = data.read() if data is not None else b""
                    total, count = total + len(body), count + 1
                    if total > MAX_BYTES or count > MAX_ENTRIES:
                        item.problem = "the folder is too large to be a hosted source"
                        break
                    out.writestr(name[len(root) :].lstrip("/") if root else name, body)
            if item.problem is None:
                item.archive = buffer.getvalue()


def _card(relative: str, data: bytes) -> ImportItem:
    item = ImportItem(
        "a2a_card", relative, None, "one_administrator",
        "a remote agent runs elsewhere, behind the organisation's egress rules (ADR 0062)",
        content=sha256(data),
    )  # fmt: skip
    try:
        doc = _parse(relative, data)
    except SourceRefused as refusal:
        item.problem = str(refusal)
        return item
    if isinstance(doc, dict):
        item.name = _text(doc.get("name"), 200)
        endpoint = _text(doc.get("url"), 2000)
        if endpoint and endpoint.startswith("https://"):
            # The card is served where the repository keeps it: its file name says which well-known path.
            well_known = (
                ".well-known/agent.json" if relative.endswith("agent.json") else ".well-known/agent-card.json"
            )
            item.card_url = f"{endpoint.rstrip('/')}/{well_known}"
        else:
            item.notes = ["the card names no https `url`: it is listed, not registered"]
    else:
        item.problem = "an A2A card is a JSON object"
    return item


def snapshot(content: bytes, path: str) -> tuple[list[ImportItem], str]:
    """The items of a tarball under `path` and the digest the preview is bound to."""
    documents = read_documents(content, path)
    found = read_tarball(content, path)
    items = detect(documents, found.skills, found.licences)
    return items, preview_digest(items)


def snapshot_upload(document: str) -> tuple[list[ImportItem], str]:
    """The same for one uploaded file (YAML or JSON text): the item is read as `agents/<upload>`."""
    if len(document.encode()) > MAX_DOCUMENT:
        raise SourceRefused(f"the document is larger than {MAX_DOCUMENT // 1024} KiB")
    name = "agents/upload.json" if document.lstrip().startswith("{") else "agents/upload.yaml"
    items = detect({name: document.encode()})
    return items, preview_digest(items)


__all__ = [
    "API_VERSION",
    "KIND",
    "ImportItem",
    "declared_agent",
    "detect",
    "preview_digest",
    "read_documents",
    "sha256",
    "snapshot",
    "snapshot_upload",
]

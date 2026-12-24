#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Refuses a change of the published contracts that breaks a client of the last released version.

    python tools/api_breaking.py check                 # against the highest local `v*` tag
    python tools/api_breaking.py check --base v1.2.3
    git ls-remote --tags --refs origin 'v*' | python tools/api_breaking.py latest-tag

It compares `packages/contracts` (the three OpenAPI documents and the JSON schemas) with the same files at
the tag. Breaking, for a client built against the tag:

* a removed operation, success answer, content type, parameter, schema file, property or union member;
* something newly required in what the client sends, or no longer guaranteed in what it reads;
* a type narrowed in what it sends or widened in what it reads, and an accepted `enum` value removed.

Not flagged: additions, and new values of an `enum` the client reads. Length, range and pattern
constraints are not compared.

A break that is meant is listed in `tools/api_breaking_allow.yaml` with its reason, reviewed with the change.
An entry that matches nothing any more (the next release carries the break) is reported, not refused.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import shutil
import subprocess
import sys
from collections.abc import Mapping
from typing import Any

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
CONTRACTS = "packages/contracts"
OPENAPI = ("openapi.yaml", "outpost-door.yaml", "relay.yaml")
ALLOW = "tools/api_breaking_allow.yaml"
METHODS = ("get", "put", "post", "delete", "patch", "head", "options")
GIT = shutil.which("git") or "git"
TAG = re.compile(r"v(\d+)\.(\d+)\.(\d+)$")

#: What the client does with a schema: it sends it, reads it, or (the JSON schema files) either.
REQUEST, RESPONSE, BOTH = "request", "response", "both"

Schema = Mapping[str, Any]


class Diff:
    """The breaks between two versions of one document."""

    def __init__(self, file: str, old: Schema, new: Schema) -> None:
        self.file, self.old, self.new = file, old, new
        self.found: set[str] = set()
        self._seen: set[tuple[str, str, str]] = set()

    def note(self, where: str, what: str) -> None:
        self.found.add(f"{self.file} {where}: {what}")

    # ── resolving ──

    @staticmethod
    def resolve(node: Any, document: Schema) -> tuple[Schema, str]:
        """The schema behind local `$ref`s, and the last one's name ('' for an inline schema)."""
        name = ""
        for _ in range(20):
            if not isinstance(node, Mapping):
                return {}, name
            ref = node.get("$ref")
            if not isinstance(ref, str) or not ref.startswith("#/"):
                return node, name
            name = ref.rsplit("/", 1)[-1]
            node = document
            for part in ref[2:].split("/"):
                node = node.get(part.replace("~1", "/").replace("~0", "~"), {})
        return {}, name

    def flat(self, node: Schema, document: Schema) -> Schema:
        """`allOf` merged into one schema: its properties and its required names."""
        if "allOf" not in node:
            return node
        merged: dict[str, Any] = {k: v for k, v in node.items() if k != "allOf"}
        properties = dict(merged.get("properties", {}))
        required = list(merged.get("required", []))
        for part in node["allOf"]:
            inner = self.flat(self.resolve(part, document)[0], document)
            properties.update(inner.get("properties", {}))
            required += inner.get("required", [])
            for key, value in inner.items():
                merged.setdefault(key, value)
        merged["properties"], merged["required"] = properties, required
        return merged

    def options(self, node: Schema, document: Schema) -> dict[str, Any]:
        """The members of a union other than `null`, by name."""
        members = node.get("anyOf") or node.get("oneOf") or []
        found: dict[str, Any] = {}
        for index, member in enumerate(members):
            inner, name = self.resolve(member, document)
            if inner.get("type") != "null":
                found[name or inner.get("title") or str(inner.get("type") or index)] = member
        return found

    def types(self, node: Schema, document: Schema) -> set[str]:
        """The JSON types it admits; empty when it admits anything."""
        declared = node.get("type")
        if declared:
            return {declared} if isinstance(declared, str) else set(declared)
        members = node.get("anyOf") or node.get("oneOf")
        if members:
            found: set[str] = set()
            for member in members:
                inner = self.types(self.flat(self.resolve(member, document)[0], document), document)
                if not inner:
                    return set()
                found |= inner
            return found
        return {"object"} if "properties" in node else set()

    # ── comparing ──

    def schema(self, old: Any, new: Any, side: str, where: str) -> None:
        before, old_name = self.resolve(old, self.old)
        after, new_name = self.resolve(new, self.new)
        if old_name:
            where = old_name
            key = (old_name, new_name, side)
            if key in self._seen:
                return
            self._seen.add(key)
        before, after = self.flat(before, self.old), self.flat(after, self.new)
        self._types(before, after, side, where)
        self._values(before, after, side, where)
        self._object(before, after, side, where)
        for keyword, mark in (("items", "[]"), ("additionalProperties", "{}")):
            if isinstance(before.get(keyword), Mapping) and isinstance(after.get(keyword), Mapping):
                self.schema(before[keyword], after[keyword], side, where + mark)
        self._union(before, after, side, where)

    def _types(self, before: Schema, after: Schema, side: str, where: str) -> None:
        was, now = self.types(before, self.old), self.types(after, self.new)
        if was == now:
            return
        narrowed = bool(now) and (not was or bool(was - now - ({"integer"} if "number" in now else set())))
        widened = bool(was) and (not now or bool(now - was - ({"integer"} if "number" in was else set())))
        if (side in (REQUEST, BOTH) and narrowed) or (side in (RESPONSE, BOTH) and widened):
            names = "/".join(sorted(was)) or "any", "/".join(sorted(now)) or "any"
            self.note(where, f"type changed from {names[0]} to {names[1]}")

    def _values(self, before: Schema, after: Schema, side: str, where: str) -> None:
        def values(node: Schema) -> list[str] | None:
            listed = [node["const"]] if "const" in node else node.get("enum")
            return None if listed is None else [json.dumps(v) for v in listed]

        was, now = values(before), values(after)
        if side == RESPONSE or now is None:
            return
        if was is None:
            self.note(where, "now limited to a list of values")
            return
        for value in sorted(set(was) - set(now)):
            self.note(where, f"value {value} removed")

    def _object(self, before: Schema, after: Schema, side: str, where: str) -> None:
        was, now = before.get("properties", {}), after.get("properties", {})
        for name in sorted(set(was) - set(now)):
            self.note(f"{where}.{name}", "property removed")
        for name in sorted(set(was) & set(now)):
            self.schema(was[name], now[name], side, f"{where}.{name}")
        required, needed = set(before.get("required", [])), set(after.get("required", []))
        if side in (REQUEST, BOTH):
            for name in sorted(needed - required):
                self.note(f"{where}.{name}", "now required")
        if side in (RESPONSE, BOTH):
            for name in sorted((required - needed) & set(now)):
                self.note(f"{where}.{name}", "no longer always present")
        closed = (
            after.get("additionalProperties") is False and before.get("additionalProperties") is not False
        )
        if side != RESPONSE and was and closed:
            self.note(where, "unknown properties are now refused")

    def _union(self, before: Schema, after: Schema, side: str, where: str) -> None:
        was, now = self.options(before, self.old), self.options(after, self.new)
        # One member on each side is the nullable form of it, whatever it is called.
        if len(was) == 1 and len(now) <= 1:
            if now:
                self.schema(next(iter(was.values())), next(iter(now.values())), side, where)
            return
        if not was and len(now) == 1:
            self.schema(before, next(iter(now.values())), side, where)
            return
        if was and not now:
            if len(was) == 1:
                self.schema(next(iter(was.values())), after, side, where)
            return
        for name in sorted(set(was) - set(now)):
            self.note(where, f"union member {name} removed")
        for name in sorted(set(was) & set(now)):
            self.schema(was[name], now[name], side, f"{where}|{name}")

    # ── OpenAPI ──

    @staticmethod
    def operations(document: Schema) -> dict[tuple[str, str], tuple[str, Schema, list[Any]]]:
        """By method and path, the parameters' names apart: renaming `{id}` breaks nobody."""
        found = {}
        for path, item in document.get("paths", {}).items():
            for method in METHODS:
                if method in item:
                    key = (method.upper(), re.sub(r"\{[^}]*\}", "{}", path))
                    found[key] = (path, item[method], item.get("parameters", []))
        return found

    def parameters(self, shared: list[Any], operation: Schema, document: Schema) -> dict[str, Schema]:
        listed = [self.resolve(p, document)[0] for p in [*shared, *operation.get("parameters", [])]]
        return {f"{p['in']} {p['name']}": p for p in listed if p.get("in") != "path"}

    def openapi(self) -> set[str]:
        new = self.operations(self.new)
        for key, (path, was, shared) in self.operations(self.old).items():
            where = f"{key[0]} {path}"
            if key not in new:
                self.note(where, "operation removed")
                continue
            _, now, now_shared = new[key]
            self._parameters(
                where, self.parameters(shared, was, self.old), self.parameters(now_shared, now, self.new)
            )
            self._body(where, was, now)
            self._responses(where, was, now)
        return self.found

    def _parameters(self, where: str, was: dict[str, Schema], now: dict[str, Schema]) -> None:
        for name in sorted(set(was) - set(now)):
            self.note(where, f"parameter `{name}` removed")
        for name, parameter in sorted(now.items()):
            if parameter.get("required") and not was.get(name, {}).get("required"):
                self.note(where, f"parameter `{name}` now required")
            if name in was:
                self.schema(
                    was[name].get("schema", {}), parameter.get("schema", {}), REQUEST, f"{where} {name}"
                )

    def _content(self, where: str, was: Schema, now: Schema, side: str) -> None:
        before, after = was.get("content", {}), now.get("content", {})
        for media in sorted(before):
            if media not in after:
                self.note(where, f"content type {media} removed")
                continue
            self.schema(before[media].get("schema", {}), after[media].get("schema", {}), side, where)

    def _body(self, where: str, was: Schema, now: Schema) -> None:
        before = self.resolve(was.get("requestBody", {}), self.old)[0]
        after = self.resolve(now.get("requestBody", {}), self.new)[0]
        if after.get("required") and not before.get("required"):
            self.note(where, "request body now required")
        if before and after:
            self._content(f"{where} request", before, after, REQUEST)

    def _responses(self, where: str, was: Schema, now: Schema) -> None:
        for code, response in was.get("responses", {}).items():
            if not str(code).startswith("2"):
                continue
            if code not in now.get("responses", {}):
                self.note(where, f"answer {code} removed")
                continue
            before = self.resolve(response, self.old)[0]
            after = self.resolve(now["responses"][code], self.new)[0]
            self._content(f"{where} answer {code}", before, after, RESPONSE)


class _Yaml12(getattr(yaml, "CSafeLoader", yaml.SafeLoader)):  # type: ignore[misc]
    """OpenAPI is YAML 1.2: `off`, `on`, `yes` and `no` are words, only `true` and `false` are booleans.
    PyYAML reads 1.1, where quoting `off` in an `enum` would look like a value removed."""


_Yaml12.yaml_implicit_resolvers = {
    first: [(tag, regex) for tag, regex in resolvers if tag != "tag:yaml.org,2002:bool"]
    for first, resolvers in _Yaml12.yaml_implicit_resolvers.items()
}
_Yaml12.add_implicit_resolver(
    "tag:yaml.org,2002:bool", re.compile(r"^(?:true|false|True|False)$"), list("tTfF")
)


def compare(old: Mapping[str, str], new: Mapping[str, str]) -> set[str]:
    """`old` and `new`: the contract files' texts by their path under `packages/contracts`."""
    found: set[str] = set()
    for name, text in sorted(old.items()):
        if name not in new:
            found.add(f"{name} (file): removed")
            continue
        if text == new[name]:
            continue
        before = yaml.load(text, Loader=_Yaml12)  # noqa: S506 - a safe loader
        after = yaml.load(new[name], Loader=_Yaml12)  # noqa: S506 - the same
        diff = Diff(name, before, after)
        if name in OPENAPI:
            found |= diff.openapi()
        else:
            diff.schema(before, after, BOTH, str(before.get("title") or "(root)"))
            for each in sorted(before.get("$defs", {})):
                if each in after.get("$defs", {}):
                    ref = {"$ref": f"#/$defs/{each}"}
                    diff.schema(ref, ref, BOTH, each)
            found |= diff.found
    return found


def git(*args: str) -> str:
    done = subprocess.run(  # noqa: S603 - a fixed program; the arguments are refs and paths
        [GIT, *args], cwd=ROOT, capture_output=True, text=True, check=True, encoding="utf-8"
    )
    return done.stdout


def published(name: str) -> bool:
    return name in OPENAPI or (name.startswith("schemas/") and name.endswith(".schema.json"))


def at_tag(tag: str) -> dict[str, str]:
    listed = git("ls-tree", "-r", "--name-only", tag, "--", CONTRACTS).split()
    names = [path.removeprefix(f"{CONTRACTS}/") for path in listed]
    return {name: git("show", f"{tag}:{CONTRACTS}/{name}") for name in names if published(name)}


def working_tree() -> dict[str, str]:
    base = ROOT / CONTRACTS
    names = [p.relative_to(base).as_posix() for p in base.rglob("*") if p.is_file()]
    return {name: (base / name).read_text(encoding="utf-8") for name in names if published(name)}


def latest_tag(lines: list[str]) -> str:
    """The highest release among refs or tag names, '' without one."""
    versions = []
    for line in lines:
        name = line.split()[-1].removeprefix("refs/tags/") if line.strip() else ""
        if match := TAG.fullmatch(name):
            versions.append((tuple(int(part) for part in match.groups()), name))
    return max(versions)[1] if versions else ""


def allowed(text: str) -> dict[str, str]:
    entries = yaml.safe_load(text) or []
    for entry in entries:
        if not str(entry.get("reason", "")).strip() or not entry.get("change"):
            raise SystemExit(f"{ALLOW}: every entry needs a `change` and a `reason`, got {entry}")
    return {str(entry["change"]): str(entry["reason"]) for entry in entries}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    checking = commands.add_parser("check")
    checking.add_argument("--base", help="the released tag (default: the highest local one)")
    commands.add_parser("latest-tag")
    args = parser.parse_args(argv)

    if args.command == "latest-tag":
        tag = latest_tag(sys.stdin.read().splitlines())
        print(tag)
        return 0 if tag else 1

    base = args.base or latest_tag(git("tag", "--list", "v*").split())
    if not base:
        print("api-breaking: no release tag here, nothing compared (fetch the tags)")
        return 0
    found = compare(at_tag(base), working_tree())
    allow_file = ROOT / ALLOW
    listed = allowed(allow_file.read_text(encoding="utf-8")) if allow_file.is_file() else {}
    for stale in sorted(set(listed) - found):
        print(f"note: {ALLOW} lists a change that is no longer there, remove it: {stale}")
    refused = sorted(found - set(listed))
    if refused:
        print(f"{len(refused)} breaking change(s) of the contracts since {base}:", file=sys.stderr)
        for each in refused:
            print(f"  - change: {json.dumps(each)}", file=sys.stderr)
        print(
            f"Keep the old shape, or, if the break is meant, add the lines above to {ALLOW}, each with a "
            "`reason`, and say it in the release's upgrade notes.",
            file=sys.stderr,
        )
        return 1
    print(f"api-breaking: no unlisted break since {base} ({len(found)} listed)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

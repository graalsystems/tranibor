# SPDX-License-Identifier: Apache-2.0
"""A route that changes something records it, or `silent_routes.tsv` says why not (ADR 0359).

The routes are the application's own (`create_app`), the call graph is read from the source, once per file:
a function is followed when a route, or what it calls, names it as a module's function, a module attribute
(`service.open_interface`), `self.`/`cls.` or `Class.method`. A method called on any other object is NOT
followed: the analysis would rather report a route that does record (and be told where, in the list)
than believe one that does not. It does not prove that the row is written on every path, nor that it
says enough."""

from __future__ import annotations

import ast
import inspect
from functools import cache
from pathlib import Path

from fastapi import routing

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "apps" / "api" / "src"
ALLOWLIST = Path(__file__).with_name("silent_routes.tsv")
CHANGING = frozenset({"POST", "PUT", "PATCH", "DELETE"})
RECORD = ("tranibor_api.audit", "record")

Function = ast.FunctionDef | ast.AsyncFunctionDef
#: A function of the source: its module and its name, `Class.method` for a method.
Key = tuple[str, str]


class Module:
    def __init__(self, name: str, tree: ast.Module, is_package: bool) -> None:
        self.functions: dict[str, Function] = {}
        self.classes: dict[str, list[str]] = {}
        self.imports: dict[str, tuple[str, str | None]] = {}
        for node in tree.body:
            if isinstance(node, Function):
                self.functions[node.name] = node
            elif isinstance(node, ast.ClassDef):
                self.classes[node.name] = [f.name for f in node.body if isinstance(f, Function)]
                for f in node.body:
                    if isinstance(f, Function):
                        self.functions[f"{node.name}.{f.name}"] = f
        # Imports anywhere in the module: a lazy one inside a function breaks a cycle and calls the same.
        package = name.split(".") if is_package else name.split(".")[:-1]
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                base = package[: len(package) - (node.level - 1)] if node.level else []
                source = ".".join([*base, *([node.module] if node.module else [])])
                for alias in node.names:
                    self.imports[alias.asname or alias.name] = (source, alias.name)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    self.imports[alias.asname or alias.name] = (alias.name, None)


class Graph:
    def __init__(self, source: Path) -> None:
        self.source = source
        self.module = cache(self._parse)
        self.calls = cache(self._calls)

    def _parse(self, name: str) -> Module | None:
        path = self.source.joinpath(*name.split("."))
        for candidate, is_package in ((path.with_suffix(".py"), False), (path / "__init__.py", True)):
            if candidate.is_file():
                return Module(name, ast.parse(candidate.read_text(encoding="utf-8")), is_package)
        return None

    def resolve(self, module: str, name: str, seen: frozenset[Key] = frozenset()) -> tuple[str, str] | None:
        """What `name` means in `module`: `("module", it)` or `(a module, a function or class of it)`."""
        found = self.module(module)
        if found is None:
            return None
        if name in found.functions or name in found.classes:
            return (module, name)
        if name not in found.imports or (module, name) in seen:
            return None
        source, imported = found.imports[name]
        if imported is None:
            return ("module", source)
        if self.module(f"{source}.{imported}") is not None:
            return ("module", f"{source}.{imported}")
        return self.resolve(source, imported, seen | {(module, name)})

    def _named(self, module: str, function: str, node: ast.expr) -> list[Key]:
        if isinstance(node, ast.Name):
            found = self.resolve(module, node.id)
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            owner = node.value.id
            if owner in ("self", "cls") and "." in function:
                found = (module, f"{function.split('.', maxsplit=1)[0]}.{node.attr}")
            else:
                base = self.resolve(module, owner)
                if base is None:
                    return []
                if base[0] == "module":
                    found = self.resolve(base[1], node.attr)
                else:
                    found = (base[0], f"{base[1]}.{node.attr}")
        else:
            return []
        if found is None or found[0] == "module":
            return []
        target = self.module(found[0])
        assert target is not None
        if found[1] in target.classes:  # naming a class runs its constructor at most
            return [(found[0], f"{found[1]}.{m}") for m in ("__init__", "__post_init__")]
        return [found]

    def _calls(self, key: Key) -> frozenset[Key]:
        module, function = key
        found = self.module(module)
        node = found.functions.get(function) if found else None
        if node is None:
            return frozenset()
        named: set[Key] = set()
        # The body only: what a signature or a decorator names is not what the request does.
        for statement in node.body:
            for child in ast.walk(statement):
                if isinstance(child, ast.Name | ast.Attribute) and isinstance(child.ctx, ast.Load):
                    named.update(self._named(module, function, child))
        return frozenset(named)

    def records(self, start: Key) -> bool:
        seen: set[Key] = set()
        left = [start]
        while left:
            key = left.pop()
            if key == RECORD:
                return True
            if key not in seen:
                seen.add(key)
                left.extend(self.calls(key))
        return False


def changing_routes() -> dict[str, Key]:
    """`"POST /api/v1/…"` -> the function serving it, for every route of the core that changes something."""
    from tranibor_api.main import create_app

    routes: dict[str, Key] = {}
    for route in routing.iter_route_contexts(create_app().routes):
        endpoint = getattr(route, "endpoint", None)
        if endpoint is None:
            continue
        endpoint = inspect.unwrap(endpoint)
        if not endpoint.__module__.startswith("tranibor_api"):
            continue
        for method in CHANGING & set(route.methods or ()):
            routes[f"{method} {route.path}"] = (endpoint.__module__, endpoint.__qualname__)
    return routes


def allowlist() -> dict[str, str]:
    entries: dict[str, str] = {}
    for line in ALLOWLIST.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        method, path, reason = line.split("\t")
        assert f"{method} {path}" not in entries, f"listed twice: {method} {path}"
        assert reason.strip(), f"no reason: {method} {path}"
        entries[f"{method} {path}"] = reason
    return entries


@cache
def silent_routes() -> frozenset[str]:
    graph = Graph(SOURCE)
    routes = changing_routes()
    unread = [name for name, (module, function) in routes.items() if not _found(graph, module, function)]
    assert not unread, f"routes whose function this guard cannot read, teach it: {sorted(unread)}"
    return frozenset(name for name, key in routes.items() if not graph.records(key))


def _found(graph: Graph, module: str, function: str) -> bool:
    found = graph.module(module)
    return found is not None and function in found.functions


def test_a_route_that_changes_something_records_it_or_says_why() -> None:
    unexplained = sorted(silent_routes() - set(allowlist()))
    assert not unexplained, (
        "These routes change something and never reach `tranibor_api.audit.record`:\n  "
        + "\n  ".join(unexplained)
        + "\nRecord the gesture (ids and closed values only, never a text a person typed), or, when there is "
        f"truly nothing to record or it is recorded elsewhere, add the route to {ALLOWLIST.name} with the "
        "reason."
    )


def test_the_list_of_silent_routes_only_shrinks() -> None:
    stale = sorted(set(allowlist()) - silent_routes())
    assert not stale, f"these records now, or is gone: remove it from {ALLOWLIST.name}:\n  " + "\n  ".join(
        stale
    )


def test_the_reading_of_the_source_follows_calls_and_nothing_else(tmp_path: Path) -> None:
    package = tmp_path / "tranibor_api"
    (package / "services").mkdir(parents=True)
    (package / "audit.py").write_text("async def record(): ...\n")
    (package / "services" / "__init__.py").write_text("")
    (package / "services" / "things.py").write_text(
        "from ..audit import record\n"
        "async def kept():\n    await record()\n"
        "class Box:\n    async def record(self): ...\n    async def put(self):\n        await self.record()\n"
    )
    (package / "routes.py").write_text(
        "from .services import things\n"
        "from .services.things import Box\n"
        "async def through_a_module():\n    await things.kept()\n"
        "async def its_own_method(box: Box):\n    await Box.put(box)\n"
        "async def on_an_object(adapter):\n    await adapter.record()\n"
    )
    graph = Graph(tmp_path)
    assert graph.records(("tranibor_api.routes", "through_a_module"))
    assert not graph.records(("tranibor_api.routes", "its_own_method"))
    assert not graph.records(("tranibor_api.routes", "on_an_object"))

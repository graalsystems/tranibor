# SPDX-License-Identifier: Apache-2.0
"""S95-14: no cookie of the platform has a `Domain` (ADR 0301 point 3).

A cookie without a `Domain` belongs to the host that set it. With one, a browser sends it to every
sub-domain, the content host included when it is a sibling (`content.example.com` beside
`app.example.com`), which is where a page written by a model is served from. Nothing on the content host
reads a cookie, but the host is the second wall of that design because it receives none: one attribute
added here would take it down without a word.

This test reads the source of everything that can set one: Starlette's `set_cookie` and `delete_cookie`, a
cookie written by hand, and the console's `document.cookie` and cookie jar. What the API really answers
is checked as well, in `apps/api/tests/test_cookies_secure.py`.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PYTHON = [path for where in ("apps", "packages", "plugins") for path in sorted(ROOT.glob(f"{where}/*/src"))]
CONSOLE = ROOT / "apps" / "web" / "src"
#: Starlette's signature: key, value, max_age, expires, path, domain / key, path, domain.
POSITION = {"set_cookie": 5, "delete_cookie": 2}
ATTRIBUTE = re.compile(r"(?i)(?:^|[;\s\"'`{])domain\s*[=:]")


def _calls(tree: ast.AST) -> list[ast.Call]:
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in POSITION
    ]


def _python_domains(source: str) -> list[int]:
    """The lines that give a cookie a `Domain`, or may: a `**mapping` hides what it holds."""
    tree = ast.parse(source)
    lines = [
        call.lineno
        for call in _calls(tree)
        if len(call.args) > POSITION[call.func.attr]  # type: ignore[attr-defined]
        or any(keyword.arg in {"domain", None} for keyword in call.keywords)
    ]
    # A cookie written by hand, an `f"Domain={…}"` or a `"; Domain=…"` beside a `set-cookie`.
    if "set-cookie" in source.lower():
        lines += [
            node.lineno
            for node in ast.walk(tree)
            if isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and re.search(r"(?i)(^|;)\s*domain\s*=", node.value)
        ]
    return sorted(lines)


#: `document.cookie = …`, `cookies().set(…)`, a `Set-Cookie` written by hand, the Cookie Store API.
WRITES = re.compile(
    r"document\.cookie\s*=[^=]|[Cc]ookies?\w*(?:\(\))?\)?\.(?:set|delete)\(|[Ss]et-[Cc]ookie|cookieStore"
)


def _console_domains(source: str) -> list[int]:
    """The same for the console: the lines of the statements that write a cookie and name a `Domain`."""
    found = []
    for written in WRITES.finditer(source):
        statement = source[written.start() :].partition(";\n")[0]
        if ATTRIBUTE.search(statement):
            found.append(source.count("\n", 0, written.start()) + 1)
    return found


def test_no_cookie_the_python_code_sets_has_a_domain() -> None:
    callers: list[str] = []
    for package in PYTHON:
        for path in sorted(package.rglob("*.py")):
            source = path.read_text(encoding="utf-8")
            if "cookie" not in source.lower():
                continue
            found = _python_domains(source)
            assert not found, f"{path.relative_to(ROOT)}:{found[0]} gives a cookie a Domain (ADR 0301)"
            if _calls(ast.parse(source)):
                callers.append(path.name)
    # The places known on 2026-12-14: the rule would be vacuous if the calls were no longer seen.
    assert {"doors.py", "auth.py", "saml.py"} <= set(callers)


def test_no_cookie_the_console_sets_has_a_domain() -> None:
    writers: list[str] = []
    for path in sorted([*CONSOLE.rglob("*.ts"), *CONSOLE.rglob("*.tsx")]):
        source = path.read_text(encoding="utf-8")
        found = _console_domains(source)
        assert not found, f"{path.relative_to(ROOT)}:{found[0]} gives a cookie a Domain (ADR 0301)"
        if re.search(r"document\.cookie\s*=[^=]", source):
            writers.append(path.name)
    assert "remembered-org.ts" in writers


@pytest.mark.parametrize(
    "source",
    [
        'response.set_cookie(name, value, httponly=True, domain=".example.com")',
        'response.set_cookie(name, value, 60, None, "/", ".example.com")',
        "response.set_cookie(name, value, **attributes)",
        'response.delete_cookie(name, "/", ".example.com")',
        'headers.append((b"set-cookie", "; ".join([f"{name}=1", f"Domain={host}"])))',
        'header = {"Set-Cookie": "a=1; Path=/; domain=example.com"}',
    ],
)
def test_the_rule_sees_each_way_python_writes_one(source: str) -> None:
    assert _python_domains(source) == [1]


@pytest.mark.parametrize(
    "source",
    [
        "document.cookie = `${NAME}=1; path=/; domain=${host}; samesite=lax`;\n",
        'document.cookie = "a=1; Domain=.example.com";\n',
        '(await cookies()).set("a", "1", { path: "/", domain: "example.com" });\n',
        'response.cookies.set({ name: "a", value: "1",\n  domain: host });\n',
        'response.headers.append("Set-Cookie", `a=1; Domain=${host}`);\n',
    ],
)
def test_the_rule_sees_each_way_the_console_writes_one(source: str) -> None:
    assert _console_domains(source) == [1]


def test_the_rule_lets_the_present_cookies_be() -> None:
    assert _python_domains('response.set_cookie(name, value, max_age=1, path="/x", samesite="lax")') == []
    assert _console_domains("document.cookie = `${NAME}=1; Path=/; SameSite=Lax`;\nconst domain = 1;\n") == []

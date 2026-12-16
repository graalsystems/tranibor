# SPDX-License-Identifier: Apache-2.0
"""A page and a diagram are shown in the organisation's colours (S95-19, ADR 0301): as CSS variables written
in what is served, never in what is kept."""

from __future__ import annotations

import re
import time
from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_adapters.fakes import FakeObjectStore
from tranibor_api.content import look
from tranibor_api.extensions import declare_theme_provider, reset
from tranibor_api.theme import DEFAULT_THEME, effective_tokens

from .kits.artifact_pages import API, DIAGRAM, OWNER, PAGE, Enter, a_page, as_served, ask, opened, token_of
from .theme_fixtures import sample

LIGHT, DARK = effective_tokens(DEFAULT_THEME, "light"), effective_tokens(DEFAULT_THEME, "dark")


@pytest.fixture(autouse=True)
def _clean_seams() -> Iterator[None]:
    reset()
    yield
    reset()


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (b"<!doctype html>", b"<html lang='en'><p>a</p>"),
        (b"\xef\xbb\xbf\n <!-- a page --> <!DOCTYPE HTML PUBLIC 'x'>", b"<p>a</p>"),
        (b"", b"<p>no doctype</p><!doctype html>"),
        (b"", b"<!doctype html"),
        (b"", b""),
    ],
)
def test_the_style_follows_the_doctype(before: bytes, after: bytes) -> None:
    """Before it, the browser would read the page in quirks mode."""
    assert look.dressed(before + after, b"[style]") == before + b"[style]" + after


@pytest.mark.parametrize("hostile", [b" " * 2**21, b"<!--" * 2**19, b"<?" * 2**20, b"<!-- -->" * 2**18])
def test_a_page_made_to_be_slow_to_read_is_not(hostile: bytes) -> None:
    started = time.monotonic()
    assert look.dressed(hostile, b"[style]").startswith(b"[style]")
    assert time.monotonic() - started < 2


def test_the_console_s_mode_decides_and_without_it_the_browser_does() -> None:
    light, dark = look.style(DEFAULT_THEME, "light").decode(), look.style(DEFAULT_THEME, "dark").decode()
    for role in look.ROLES:
        assert f"--theme-{role}:{LIGHT[role]};" in light and f"--theme-{role}:{DARK[role]};" in dark
    assert "@media" not in light + dark
    both = look.style(DEFAULT_THEME, None).decode()
    first, _, second = both.partition("@media (prefers-color-scheme:dark)")
    assert LIGHT["primary"] in first and DARK["primary"] in second
    assert [look.mode_of(asked) for asked in ("light", "dark", "Dark", "", None)] == [
        "light",
        "dark",
        *[None] * 3,
    ]


def test_only_colours_are_written(monkeypatch: pytest.MonkeyPatch) -> None:
    hostile = dict(LIGHT, primary="red}</style><script>alert(1)</script>", border="url(https://evil.example)")
    monkeypatch.setattr(look, "effective_tokens", lambda theme, mode: hostile)
    said = look.style(DEFAULT_THEME, "light").decode()
    assert "evil" not in said and "script" not in said
    assert "--theme-primary:" not in said and "--theme-background:" in said


@pytest.mark.usefixtures("content_host")
@pytest.mark.parametrize("data", [PAGE, DIAGRAM])
async def test_a_page_is_served_in_the_organisation_s_colours_and_kept_without_them(
    client: AsyncClient, people: Enter, page_store: FakeObjectStore, data: bytes
) -> None:
    asked: list[str | None] = []

    def provider(session: Any, org: str | None) -> dict[str, Any]:
        asked.append(org)
        return sample()

    declare_theme_provider(provider)
    owner = await people(OWNER)
    kind = {"type_": "mermaid", "layout": "diagram"} if data == DIAGRAM else {}
    head = await a_page(page_store, data=data, **kind)
    token = token_of(await ask(owner, head))
    shell = await opened(client, token, "s")
    assert asked == [], "the shell has no colour: its frame is the page's"
    assert "--theme-" not in shell.text
    for mode in ("light", "dark"):
        served = await opened(client, f"{token}?mode={mode}")
        assert served.status_code == 200
        ours = effective_tokens(sample(), mode)
        assert ours["primary"] != effective_tokens(DEFAULT_THEME, mode)["primary"], "the sample has its own"
        assert re.match(r"<!doctype html><style>:root\{--theme-background:", served.text)
        assert f"--theme-primary:{ours['primary']};" in served.text
    assert set(asked) == {"northwind"}
    # What is kept and what is downloaded hold none of it.
    source = await owner.get(f"{API}/artifacts/{head}/versions/1/export")
    assert source.content == data


@pytest.mark.usefixtures("content_host")
async def test_colours_that_cannot_be_read_do_not_keep_a_page_from_opening(
    client: AsyncClient, people: Enter, page_store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import artifact_pages

    async def broken(*_: Any) -> Any:
        raise RuntimeError("the themes cannot be read")

    owner = await people(OWNER)
    token = token_of(await ask(owner, await a_page(page_store)))
    monkeypatch.setattr(artifact_pages, "resolve_theme", broken)
    served = await opened(client, token)
    assert (served.status_code, served.content) == (200, as_served(PAGE))

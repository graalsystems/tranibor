# SPDX-License-Identifier: Apache-2.0
"""`tranibor-render-check INPUT OUTPUT`: files in, `findings.json` out, and nothing read outside the input."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from tranibor_render_check import cli

from ._checker import deck


def _run(source: Path, out: Path) -> tuple[int, dict[str, Any]]:
    code = cli.main([str(source), str(out), "--libs", str(source / "no-libs")])
    return code, json.loads((out / "findings.json").read_text(encoding="utf-8"))


def _request(source: Path, request: object) -> Path:
    source.mkdir(parents=True, exist_ok=True)
    (source / "request.json").write_text(json.dumps(request), encoding="utf-8")
    return source


@pytest.mark.parametrize(
    "request_",
    [
        {},
        {"page": {"origin": "https://x.invalid", "headers": {}, "documents": {"light": "light.html"}}},
        {"exports": [{"format": "pdf", "file": "export.pdf"}]},
        {"exports": [{"format": "pptx", "file": "../secret.pptx"}]},
        {"exports": [{"format": "pptx", "file": "absent.pptx"}]},
    ],
)
def test_an_input_the_program_does_not_understand_is_not_checked(tmp_path: Path, request_: object) -> None:
    code, written = _run(_request(tmp_path / "in", request_), tmp_path / "out")
    assert code == 2
    assert written["status"] == "not_checked" and written["reason"]


def test_a_linked_file_is_not_read(tmp_path: Path) -> None:
    secret = tmp_path / "secret.pptx"
    secret.write_bytes(deck(overlap=True))
    source = _request(tmp_path / "in", {"exports": [{"format": "pptx", "file": "export.pptx"}]})
    (source / "export.pptx").symlink_to(secret)
    code, written = _run(source, tmp_path / "out")
    assert (code, written["status"]) == (2, "not_checked")


def test_a_deck_is_checked_for_overlaps_and_an_export_nobody_could_draw_is_a_finding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path / "no-programs"))
    source = _request(tmp_path / "in", {"exports": [{"format": "pptx", "file": "export.pptx"}]})
    (source / "export.pptx").write_bytes(deck(overlap=True))
    code, written = _run(source, tmp_path / "out")
    assert code == 0 and written["status"] == "failed"
    overlap, failed = written["findings"]
    assert (overlap["kind"], overlap["slide"], overlap["target"]) == ("overlap", 1, "Title / Body")
    assert failed == {
        "kind": "render_failed",
        "message": "The pptx export was not drawn: LibreOffice is not installed here",
        "format": "pptx",
    }


def test_a_deck_python_pptx_cannot_open_is_a_finding(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", str(tmp_path / "no-programs"))
    source = _request(tmp_path / "in", {"exports": [{"format": "pptx", "file": "export.pptx"}]})
    (source / "export.pptx").write_bytes(b"not a deck")
    _, written = _run(source, tmp_path / "out")
    assert written["findings"][0]["kind"] == "render_failed"
    assert written["findings"][0]["message"].startswith("The deck could not be read")


def test_only_scripts_and_fonts_are_served_from_the_libraries(tmp_path: Path) -> None:
    libs = tmp_path / "libs"
    libs.mkdir()
    for name in ("kit.js", "inter.woff2", "notes.txt"):
        (libs / name).write_bytes(b"x")
    assert sorted(cli.libraries(libs)) == ["inter.woff2", "kit.js"]
    assert cli.libraries(tmp_path / "absent") == {}


FACE = b"wOF2" + b"\x00\x01\x00\x00" + b"face" * 32


def test_a_face_of_the_title_font_is_served_at_its_address_and_named_by_its_bytes(tmp_path: Path) -> None:
    """The faces of the organisation's title font (S102-15) are served where the page loads them, beside the
    closed list; an address that is not a theme face's, or bytes another digest names, are refused."""
    import hashlib

    source = tmp_path / "in"
    source.mkdir()
    (source / "font-1.woff2").write_bytes(FACE)
    address = f"theme/northwind/{hashlib.sha256(FACE).hexdigest()}.woff2"
    assert cli.theme_faces(source, {address: "font-1.woff2"}) == {address: FACE}
    assert cli.theme_faces(source, None) == {}
    other = f"theme/northwind/{'0' * 64}.woff2"
    wrong = ({other: "font-1.woff2"}, {"chart.js": "font-1.woff2"}, {address: "../font-1.woff2"}, ["x"])
    for refused in wrong:
        with pytest.raises(cli.InputError):
            cli.theme_faces(source, refused)


async def test_the_page_s_browser_is_answered_the_face_at_its_address(tmp_path: Path) -> None:
    """`/libs/theme/<org>/<sha256>.woff2` is answered with the face, not refused as a foreign library."""
    from tranibor_render_check.page import PageInput, _Render

    origin = "https://content.render-check.invalid"
    address = f"theme/northwind/{'a' * 64}.woff2"
    page = PageInput(origin=origin, headers={}, documents={}, libraries={address: FACE})

    class Route:
        def __init__(self, url: str) -> None:
            self.request = type("Request", (), {"url": url})()
            self.fulfilled: dict[str, Any] = {}

        async def fulfill(self, **given: Any) -> None:
            self.fulfilled = given

        async def abort(self, reason: str) -> None:
            self.fulfilled = {"aborted": reason}

    render = _Render(page, "light")
    served = Route(f"{origin}/libs/{address}")
    await render.answer(served)
    assert (served.fulfilled["status"], served.fulfilled["body"]) == (200, FACE)
    assert served.fulfilled["headers"]["Content-Type"] == "font/woff2"
    unknown = Route(f"{origin}/libs/theme/northwind/{'b' * 64}.woff2")
    await render.answer(unknown)
    assert unknown.fulfilled["status"] == 404 and len(render.errors) == 1


async def test_the_page_is_opened_with_the_faces_beside_the_libraries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import hashlib

    from tranibor_render_check import page as page_module

    seen: list[Any] = []

    async def opened(page_input: Any, out: Path, report: Any) -> None:
        seen.append(page_input)

    monkeypatch.setattr(page_module, "check_page", opened)
    address = f"theme/northwind/{hashlib.sha256(FACE).hexdigest()}.woff2"
    documents = {"light": "light.html", "dark": "dark.html"}
    fonts = {address: "f.woff2"}
    page = {"origin": "https://x.invalid", "headers": {}, "documents": documents, "fonts": fonts}
    source = _request(tmp_path / "in", {"page": page})
    for name, data in (("light.html", b"<p>"), ("dark.html", b"<p>"), ("f.woff2", FACE)):
        (source / name).write_bytes(data)
    libs = tmp_path / "libs"
    libs.mkdir()
    (libs / "kit.js").write_bytes(b"x")
    await cli.check(source, tmp_path / "out", libs)
    assert seen[0].libraries == {"kit.js": b"x", address: FACE}

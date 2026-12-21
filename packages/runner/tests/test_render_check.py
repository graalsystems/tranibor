# SPDX-License-Identifier: Apache-2.0
"""`render-check` (S97-04, ADR 0309 §6): the pod reads what to open with its own token, hands it to the
checker program in a directory, and posts what the checker wrote; a checker that is missing or says nothing
readable is said as `not_checked`, never as a pass.

The checker here is a small Python script standing for `tranibor-render-check`: it records what it was given
and writes `findings.json` as the real one does (`packages/render-check`)."""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
import tranibor_contracts as contracts
from jsonschema import Draft202012Validator
from tranibor_runner import render_check as check
from tranibor_runner.config import RunnerSettings
from tranibor_runner.exits import Exit

API = "http://api.internal/api/v1/internal"
RUN_ID = "render-01a28498-a519-7d65-a20e-7fefb93b64d4"
RUN_TOKEN = "render-run-token-" + "c" * 20  # gitleaks:allow
#: The body of `postRenderCheck` (`openapi.yaml`), the contract's `RenderCheck`.
SCHEMA = contracts.load_schema("render-check.schema.json")
PAGE = {
    "origin": "https://content.render-check.invalid",
    "headers": {"Content-Security-Policy": "sandbox allow-scripts; connect-src 'none'"},
    "light": base64.b64encode(b"<!doctype html><p>light</p>").decode(),
    "dark": base64.b64encode(b"<!doctype html><p>dark</p>").decode(),
}
CHECKER = """
import json, os, pathlib, sys
source, out = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
seen = {"request": json.loads((source / "request.json").read_text()),
        "files": sorted(p.name for p in source.iterdir()), "environment": sorted(os.environ)}
pathlib.Path(SEEN).write_text(json.dumps(seen))
out.mkdir(parents=True, exist_ok=True)
(out / "findings.json").write_text(json.dumps({"status": "failed", "images": [], "findings": [
    {"kind": "overflow", "message": "The page is 336 px wider than a 390 px window", "width": 390}]}))
"""


def _settings(run_id: str = RUN_ID) -> RunnerSettings:
    return RunnerSettings(run_id=run_id, api_url=API, run_token=RUN_TOKEN)


class Platform:
    """The two routes the pod speaks to; what it posted is held to the contract."""

    def __init__(self, answer: dict[str, Any] | None = None, *, status: int = 200, fail: int = 0) -> None:
        self.answer = answer if answer is not None else {"page": PAGE, "exports": []}
        self.status = status
        self.fail = fail
        self.posted: list[dict[str, Any]] = []
        self.tokens: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith(f"/render-checks/{RUN_ID}")
        self.tokens.append(request.headers["Authorization"])
        if request.method == "GET":
            return httpx.Response(self.status, json=self.answer)
        if self.fail:
            self.fail -= 1
            return httpx.Response(503)
        body = json.loads(request.content)
        Draft202012Validator(SCHEMA).validate(body)
        self.posted.append(body)
        return httpx.Response(200, json={"status": "recorded"})


def _checker(tmp_path: Path) -> tuple[list[str], Path]:
    """The checker script, and the file where it records what it was given."""
    seen = tmp_path / "seen.json"
    script = tmp_path / "checker.py"
    script.write_text(CHECKER.replace("SEEN", repr(str(seen))), encoding="utf-8")
    return [sys.executable, str(script)], seen


async def test_the_page_is_handed_to_the_checker_and_what_it_wrote_is_posted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TRANIBOR_RUN_TOKEN", RUN_TOKEN)
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:3128")
    platform = Platform()
    command, seen = _checker(tmp_path)
    code = await check.render_check(_settings(), command=command, transport=httpx.MockTransport(platform))
    assert code is Exit.OK
    assert platform.tokens == [f"Bearer {RUN_TOKEN}"] * 2
    (posted,) = platform.posted
    assert posted["status"] == "failed" and posted["findings"][0]["kind"] == "overflow"
    given = json.loads(seen.read_text(encoding="utf-8"))
    assert given["request"]["page"]["documents"] == {"light": "light.html", "dark": "dark.html"}
    assert given["request"]["page"]["origin"] == PAGE["origin"] and "exports" not in given["request"]
    assert given["files"] == ["dark.html", "light.html", "request.json"]
    assert "TRANIBOR_RUN_TOKEN" not in given["environment"] and "HTTPS_PROXY" not in given["environment"]


def test_an_export_is_written_as_a_file_the_request_names(tmp_path: Path) -> None:
    deck = b"PK\x03\x04 a deck"
    check.write_input(
        {"page": None, "exports": [{"format": "pptx", "content": base64.b64encode(deck).decode()}]}, tmp_path
    )
    request = json.loads((tmp_path / "request.json").read_text(encoding="utf-8"))
    assert request == {"exports": [{"format": "pptx", "file": "export-1.pptx"}]}
    assert (tmp_path / "export-1.pptx").read_bytes() == deck


async def test_an_image_without_the_checker_says_not_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", "/nonexistent")
    platform = Platform()
    assert await check.render_check(_settings(), transport=httpx.MockTransport(platform)) is Exit.OK
    assert platform.posted == [{"status": "not_checked", "reason": "this image has no render checker"}]


async def test_a_checker_that_writes_nothing_is_not_a_pass(tmp_path: Path) -> None:
    platform = Platform()
    silent = [sys.executable, "-c", "import sys; print('no browser', file=sys.stderr); raise SystemExit(1)"]
    assert (
        await check.render_check(_settings(), command=silent, transport=httpx.MockTransport(platform))
        is Exit.OK
    )
    (posted,) = platform.posted
    assert posted == {"status": "not_checked", "reason": "the checker wrote nothing readable (no browser)"}


async def test_an_ended_check_has_nothing_to_open_and_another_name_is_refused(tmp_path: Path) -> None:
    over = Platform(status=409)
    assert await check.render_check(_settings(), transport=httpx.MockTransport(over)) is Exit.INPUT_NOT_FOUND
    assert over.posted == []
    assert await check.render_check(_settings("check-c1")) is Exit.INPUT_NOT_FOUND


async def test_the_answer_is_posted_again_when_the_platform_is_briefly_away(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def no_wait(_: float) -> None:
        return None

    monkeypatch.setattr(check.asyncio, "sleep", no_wait)
    platform = Platform(fail=2)
    command = [sys.executable, "-c", "import sys; raise SystemExit(1)"]
    assert (
        await check.render_check(_settings(), command=command, transport=httpx.MockTransport(platform))
        is Exit.OK
    )
    assert len(platform.posted) == 1


def test_the_title_font_s_faces_are_written_as_files_the_request_names_by_address(tmp_path: Path) -> None:
    face = b"wOF2 a face"
    address = f"theme/northwind/{'a' * 64}.woff2"
    page = {**PAGE, "fonts": {address: base64.b64encode(face).decode()}}
    check.write_input({"page": page, "exports": []}, tmp_path)
    request = json.loads((tmp_path / "request.json").read_text(encoding="utf-8"))
    assert request["page"]["fonts"] == {address: "font-1.woff2"}
    assert (tmp_path / "font-1.woff2").read_bytes() == face
    (tmp_path / "none").mkdir()
    check.write_input({"page": PAGE, "exports": []}, tmp_path / "none")
    assert "fonts" not in json.loads((tmp_path / "none" / "request.json").read_text(encoding="utf-8"))["page"]

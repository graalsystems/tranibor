# SPDX-License-Identifier: Apache-2.0
"""`tranibor-runner render-check`: a revision opened before it is delivered (ADR 0309 §6, S97-04).

The pod speaks as `render-{id}`, with a run token for that name alone. The runner reads what to open from the
platform, writes it in a directory of its own, and starts the checker program the job image carries
(`tranibor-render-check`, `packages/render-check`) with that directory in and another out, an environment cut
to what it needs (no token, no proxy variable) and a timeout. It posts what the checker wrote. A checker that
is missing, fails or says nothing readable is said as `not_checked`, with why: the revision is delivered
either way.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any, Final

import httpx
from tranibor_core.render_check import CHECKER, WAIT, parse_render_run_id

from .config import RunnerSettings
from .exits import Exit

#: The checker's own bound, under the pod's: the answer must still be posted.
CHECKER_SECONDS: Final = WAIT.total_seconds() - 30
#: What the checker inherits of the runner's environment: nothing that opens anything.
KEPT_VARIABLES: Final = ("PATH", "LANG", "LC_ALL", "PLAYWRIGHT_BROWSERS_PATH", "TRANIBOR_RENDER_CHECK_LIBS")


def _not_checked(reason: str) -> dict[str, Any]:
    return {"status": "not_checked", "reason": reason[:300]}


def write_input(answer: dict[str, Any], directory: Path) -> None:
    """The platform's answer as the checker reads it: `request.json` and the files it names."""
    request: dict[str, Any] = {}
    page = answer.get("page")
    if page:
        documents = {}
        for mode in ("light", "dark"):
            (directory / f"{mode}.html").write_bytes(base64.b64decode(page[mode]))
            documents[mode] = f"{mode}.html"
        request["page"] = {"origin": page["origin"], "headers": page["headers"], "documents": documents}
        # The title font's faces, by where the page loads them under `/libs/`; written under names of our own.
        fonts = {}
        for number, (path, content) in enumerate(sorted((page.get("fonts") or {}).items()), start=1):
            name = f"font-{number}.woff2"
            (directory / name).write_bytes(base64.b64decode(content))
            fonts[path] = name
        if fonts:
            request["page"]["fonts"] = fonts
    exports = []
    for number, export in enumerate(answer.get("exports") or [], start=1):
        name = f"export-{number}.{export['format']}"
        (directory / name).write_bytes(base64.b64decode(export["content"]))
        exports.append({"format": export["format"], "file": name})
    if exports:
        request["exports"] = exports
    (directory / "request.json").write_text(json.dumps(request), encoding="utf-8")


async def run_checker(source: Path, out: Path, command: list[str] | None = None) -> dict[str, Any]:
    """The checker on `source`; what it wrote, or `not_checked` with why."""
    argv = command or [shutil.which(CHECKER) or CHECKER]
    if command is None and shutil.which(CHECKER) is None:
        return _not_checked("this image has no render checker")
    environment = {name: os.environ[name] for name in KEPT_VARIABLES if name in os.environ}
    environment["HOME"] = str(out.parent)
    process = await asyncio.create_subprocess_exec(
        *argv,
        str(source),
        str(out),
        env=environment,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        _, stderr = await asyncio.wait_for(process.communicate(), timeout=CHECKER_SECONDS)
    except TimeoutError:
        with contextlib.suppress(ProcessLookupError):
            process.kill()
        await process.wait()
        return _not_checked(f"the checker did not end in {CHECKER_SECONDS:g} s")
    try:
        written: dict[str, Any] = json.loads((out / "findings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        said = stderr.decode("utf-8", "replace").strip().splitlines()
        return _not_checked(
            f"the checker wrote nothing readable ({said[-1][:200] if said else process.returncode})"
        )
    return written


async def render_check(
    settings: RunnerSettings,
    *,
    command: list[str] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Exit:
    """Read, open, say. `command` and `transport` are the tests' own."""
    if parse_render_run_id(settings.run_id) is None:
        return Exit.INPUT_NOT_FOUND
    url = f"{settings.api_url.rstrip('/')}/render-checks/{settings.run_id}"
    async with httpx.AsyncClient(
        transport=transport,
        timeout=httpx.Timeout(60, connect=10),
        headers={"Authorization": f"Bearer {settings.run_token}"},
    ) as client:
        try:
            asked = await client.get(url)
        except httpx.HTTPError:
            return Exit.INPUT_NOT_FOUND
        if asked.status_code >= 400:
            # Ended, or never was: nothing to open and nobody to tell.
            return Exit.INPUT_NOT_FOUND
        with tempfile.TemporaryDirectory(prefix="render-check-") as work:
            source, out = Path(work) / "in", Path(work) / "out"
            source.mkdir()
            try:
                write_input(asked.json(), source)
            except (KeyError, TypeError, ValueError) as unreadable:
                said = _not_checked(f"the platform's input could not be read: {unreadable}")
            else:
                said = await run_checker(source, out, command)
        for attempt in range(3):
            with contextlib.suppress(httpx.HTTPError):
                answer = await client.post(url, json=said)
                if answer.status_code < 500:
                    return Exit.OK if answer.status_code < 400 else Exit.INPUT_NOT_FOUND
            await asyncio.sleep(0.5 * (attempt + 1))
    return Exit.INPUT_NOT_FOUND


__all__ = ["CHECKER_SECONDS", "render_check", "run_checker", "write_input"]

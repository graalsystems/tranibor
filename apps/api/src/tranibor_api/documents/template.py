# SPDX-License-Identifier: Apache-2.0
"""An organisation's own `.pptx`, `.docx` or `.xlsx`, which its exports are written in (S95-17 and S95-22,
ADR 0295 §15).

The file is a plain presentation, document or workbook, as Office saves it: its text (a workbook's sheets) is
dropped, its design is kept. An
extension stores it and provides it (`extensions.declare_export_template_provider`); `check_in_child` is what
it asks before it stores one, in a child process as everything that opens an Office file.

Every reader of an export receives the template's parts with it, so a template holds nothing that runs (a
macro, an embedded object) and nothing Office fetches on opening (a linked picture, an attached template,
another workbook a formula reads).
"""

from __future__ import annotations

import io
import sys
import zipfile
from collections.abc import Callable
from typing import Any

from .errors import DocumentError

MAX_BYTES = 10 * 1024 * 1024
MAX_PARTS = 2_000
MAX_UNPACKED_BYTES = 100 * 1024 * 1024
_KINDS = {".pptx": "a PowerPoint presentation", ".docx": "a Word document", ".xlsx": "an Excel workbook"}
#: The parts of a package that run, or hold another file.
_ACTIVE = ("vbaproject", "/activex/", "/embeddings/", "/oleobject")
#: The parts of a workbook that read another workbook (its cached values, and the address Excel updates from).
_LINKED = ("/externallinks/",)
#: What a template is tried with: each kind of block the writers know.
SAMPLE = """# Title

A subtitle

# Content

A paragraph with **bold**, *italic* and `code`.

- one
  - under it

1. first

> A quote

# Figures

| A | B |
|---|---|
| 1 | 2 |
"""


def open_template(data: bytes, extension: str, opener: Callable[[Any], Any]) -> Any:
    """The template opened by its library; `DocumentError` (a sentence) for what it cannot open, a `.potx` or
    a `.dotx` included: Office declares another type for those."""
    try:
        return opener(io.BytesIO(data))
    except Exception as failure:  # each library has its own errors, the zip and the XML theirs
        raise DocumentError(
            f"the template is not {_KINDS[extension]}: save it as a `{extension}` file"
        ) from failure


def check(data: bytes, extension: str) -> None:
    """Raises `DocumentError` with a sentence for a template an export could not be written in, or that would
    carry something active or remote to whoever opens the export."""
    from .render import TEMPLATED, render

    if extension not in TEMPLATED:
        raise DocumentError(f"a template is one of {', '.join(TEMPLATED)}, not `{extension}`")
    if len(data) > MAX_BYTES:
        raise DocumentError(f"a template is at most {MAX_BYTES // (1024 * 1024)} MiB")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as package:
            _refuse_active_or_remote(package)
    except zipfile.BadZipFile as failure:
        raise DocumentError(f"the template is not {_KINDS[extension]}") from failure
    render(SAMPLE, extension, "Title", "0F766E", data)


def _refuse_active_or_remote(package: zipfile.ZipFile) -> None:
    from lxml import etree

    parts = package.infolist()
    if len(parts) > MAX_PARTS or sum(part.file_size for part in parts) > MAX_UNPACKED_BYTES:
        raise DocumentError("the template is too large once unpacked")
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    for part in parts:
        name = f"/{part.filename.lower()}"
        if any(active in name for active in _ACTIVE):
            raise DocumentError(f"the template holds a macro or an embedded object (`{part.filename}`)")
        if any(linked in name for linked in _LINKED):
            raise DocumentError(
                f"the template links to another workbook (`{part.filename}`): whoever opens an export "
                "would be asked to update from it; paste its values instead"
            )
        if name == "/[content_types].xml" and b"macroenabled" in package.read(part).lower():
            # An `.xlsm`, `.docm` or `.pptm` renamed, even with its macros taken out.
            raise DocumentError("the template holds a macro: save it as a file without macros")
        if not name.endswith(".rels"):
            continue
        try:
            relationships = etree.fromstring(package.read(part), parser)
        except etree.XMLSyntaxError as failure:
            raise DocumentError(f"the template's `{part.filename}` cannot be read") from failure
        for link in relationships:
            kind = str(link.get("Type") or "").rsplit("/", 1)[-1]
            if str(link.get("TargetMode") or "").lower() == "external" and kind != "hyperlink":
                raise DocumentError(
                    f"the template links to something outside the file (`{kind}`): whoever opens an export "
                    "would fetch it; embed it instead"
                )


async def check_in_child(data: bytes, extension: str, *, timeout_s: float) -> None:
    """`check` in a child process, with its time limit; raises `DocumentError` with a sentence."""
    from ..knowledge.conversion import ConversionError, run_child

    if len(data) > MAX_BYTES:
        raise DocumentError(f"a template is at most {MAX_BYTES // (1024 * 1024)} MiB")
    try:
        await run_child(
            "tranibor_api.documents.template",
            [extension],
            data,
            timeout_s=timeout_s,
            what="checking the template",
        )
    except ConversionError as failure:
        raise DocumentError(str(failure)) from failure


def main(argv: list[str]) -> int:
    try:
        check(sys.stdin.buffer.read(), argv[1])
    except DocumentError as refusal:
        sys.stderr.write(str(refusal))
        return 1
    except Exception as failure:  # a traceback is nothing to show a person
        sys.stderr.write(f"the template could not be checked ({type(failure).__name__})")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

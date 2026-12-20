# SPDX-License-Identifier: Apache-2.0
"""Writes one document, in a child process: `python -m tranibor_api.documents.render .ext`.

A JSON object `{"markdown", "title", "accent", "template"}` comes on stdin (`template`, or null: the
organisation's own design, base64), the file's bytes go to stdout; what could
not be written is one sentence on stderr. The process is started as the converter is
(`knowledge.conversion.run_child`): a bare environment, a timeout, a low priority. The content is a model's,
and the time a layout takes is the content's to decide: neither belongs on the API's event loop.
"""

from __future__ import annotations

import base64
import json
import sys
from collections.abc import Callable

from .errors import DocumentError

#: The formats a document is written in, by extension.
EXTENSIONS = (".pptx", ".docx", ".xlsx", ".md")
#: Those an organisation's template dresses.
TEMPLATED = (".pptx", ".docx", ".xlsx")


def render(markdown: str, extension: str, title: str, accent: str, template: bytes | None = None) -> bytes:
    """The file. `template`, an organisation's `.pptx`, `.docx` or `.xlsx` (`documents.template`), dresses a
    deck, a document or a workbook; a source has no design to take."""
    from .blocks import parse, xml_safe

    if extension == ".md":
        return markdown.encode("utf-8")
    write: Callable[..., bytes]
    if extension == ".pptx":
        from .pptx import write
    elif extension == ".docx":
        from .docx import write
    elif extension == ".xlsx":
        from .xlsx import write
    else:
        raise DocumentError(f"`{extension}` is not a format a document is written in")
    if template is not None and extension in TEMPLATED:
        return write(parse(markdown), xml_safe(title), accent, template)
    return write(parse(markdown), xml_safe(title), accent)


async def render_in_child(
    markdown: str,
    extension: str,
    *,
    title: str,
    accent: str,
    timeout_s: float,
    template: bytes | None = None,
) -> bytes:
    """`render` in a child process; raises `DocumentError` with a sentence on any failure."""
    from ..knowledge.conversion import ConversionError, run_child

    dress = base64.b64encode(template).decode("ascii") if template is not None else None
    asked = {"markdown": markdown, "title": title, "accent": accent, "template": dress}
    request = json.dumps(asked).encode("utf-8")
    try:
        return await run_child(
            "tranibor_api.documents.render",
            [extension],
            request,
            timeout_s=timeout_s,
            what="writing the file",
        )
    except ConversionError as failure:
        raise DocumentError(str(failure)) from failure


def main(argv: list[str]) -> int:
    asked = json.loads(sys.stdin.buffer.read())
    try:
        dress = asked.get("template")
        template = base64.b64decode(dress) if dress is not None else None
        data = render(asked["markdown"], argv[1], asked["title"], asked["accent"], template)
    except DocumentError as refusal:
        sys.stderr.write(str(refusal))
        return 1
    except Exception as failure:  # a traceback is nothing to show a person, nor a model
        sys.stderr.write(f"the file could not be written ({type(failure).__name__})")
        return 1
    sys.stdout.buffer.write(data)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

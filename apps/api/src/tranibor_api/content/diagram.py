# SPDX-License-Identifier: Apache-2.0
"""The page that draws a diagram (ADR 0296 point 1): the platform's own, a `mermaid` artifact its data.

The diagram's text travels as JSON in a `<script type="application/json">`, with the characters that could end
that element escaped: no parser of the page reads it as markup. Mermaid draws it with `securityLevel: strict`,
which the text cannot change (Mermaid ignores its own `secure` keys in a diagram's directives), so labels are
text and links are not clickable. The drawing is inserted in the same frame, under the same walls as a page
a model wrote (`headers.page_headers`).
"""

from __future__ import annotations

import json
from collections.abc import Mapping

from .libraries import Library

#: The manifest's name of the build that draws: Mermaid's own smaller one, without the layout engine under the
#: Eclipse licence that the full build carries (nor mindmaps, architecture diagrams and KaTeX).
MERMAID = "@mermaid-js/tiny"
#: Mermaid's own limit on a diagram's text (its default): past it the platform does not ask for a drawing.
MAX_CHARS = 50_000

_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Diagram</title>
<style>
:root{color-scheme:light dark}
body{margin:0;padding:16px;background:#fff;color:#1a1a1a;font:14px/1.5 system-ui,sans-serif}
#drawing svg{display:block;margin:0 auto;max-width:100%;height:auto}
pre{white-space:pre-wrap;overflow-wrap:anywhere}
@media (prefers-color-scheme:dark){body{background:#16181d;color:#e6e6e6}}
</style></head><body>
<div id="drawing"></div>
<script type="application/json" id="source">@SOURCE@</script>
<script src="/libs/@LIBRARY@"></script>
<script>
(async () => {
  const drawing = document.getElementById("drawing");
  const source = JSON.parse(document.getElementById("source").textContent);
  try {
    mermaid.initialize({
      startOnLoad: false, securityLevel: "strict", maxTextSize: @MAX@, suppressErrorRendering: true,
      theme: matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "default",
    });
    drawing.innerHTML = (await mermaid.render("diagram", source)).svg;
  } catch (error) {
    const why = document.createElement("p"), text = document.createElement("pre");
    why.textContent = "This diagram cannot be drawn: " + (error && error.message || error);
    text.textContent = source;
    drawing.replaceChildren(why, text);
  }
})();
</script></body></html>
"""


def _inert(text: str) -> str:
    """`text` as JSON no HTML parser ends early: `<`, `>` and `&` never appear in it."""
    said = json.dumps(text)
    return said.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def library_of(libraries: Mapping[str, Library]) -> str:
    """The file the page loads: the first Mermaid listed. A manifest without one is an error of the build."""
    return next(file for file, library in libraries.items() if library.name == MERMAID)


def diagram_document(text: str, library: str) -> bytes:
    # The source goes last: what it holds is never searched for the other marks.
    page = _PAGE.replace("@LIBRARY@", library).replace("@MAX@", str(MAX_CHARS))
    return page.replace("@SOURCE@", _inert(text)).encode()

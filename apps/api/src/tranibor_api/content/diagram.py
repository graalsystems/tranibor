# SPDX-License-Identifier: Apache-2.0
"""The page that draws a diagram (ADR 0301 point 1): the platform's own, a `mermaid` artifact its data.

The diagram's text travels as JSON in a `<script type="application/json">`, with the characters that could end
that element escaped: no parser of the page reads it as markup. Mermaid draws it under settings the text
cannot change (`LOCKED`, which Mermaid ignores in a diagram's own directives): `securityLevel: strict`, which
refuses script, and no HTML in labels, which `strict` alone allows, links included. Mermaid still draws an
`<a>` for a diagram's `click`, `link` and `ticket`, so the drawing is parsed aside and every address is taken
out of it before it is shown: nothing in it can be followed. A browser may resolve a link's host name as soon
as the link exists, and Mermaid measures its drawing in the page, so the document turns that off first. The
drawing is inserted in the same frame, under the same walls as a page a model wrote (`headers.page_headers`).

It is drawn in the organisation's colours, which the document receives as a page does (`look.py`). Mermaid
computes its shades and takes no CSS variable: they are read from the document first, and without them the
drawing has Mermaid's own.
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
#: The settings a diagram's own text does not change: Mermaid's own list, then what decides whether a label is
#: HTML and what CSS the drawing carries. `flowchart` and `class` are whole: `htmlLabels` has a twin in each.
LOCKED = (
    *("secure", "securityLevel", "startOnLoad", "maxTextSize", "suppressErrorRendering", "maxEdges"),
    *("htmlLabels", "flowchart", "class", "themeCSS"),
)

_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta http-equiv="x-dns-prefetch-control" content="off"><title>Diagram</title>
<style>
body{margin:0;padding:16px;font:14px/1.5 system-ui,sans-serif;
  background:var(--theme-background,#fff);color:var(--theme-foreground,#1a1a1a)}
#drawing svg{display:block;margin:0 auto;max-width:100%;height:auto}
pre{white-space:pre-wrap;overflow-wrap:anywhere}
</style></head><body>
<div id="drawing"></div>
<script type="application/json" id="source">@SOURCE@</script>
<script src="/libs/@LIBRARY@"></script>
<script>
(async () => {
  const drawing = document.getElementById("drawing");
  const root = getComputedStyle(document.documentElement);
  const colour = (role) => root.getPropertyValue("--theme-" + role).trim();
  const [page, surface, ink] = [colour("background"), colour("surface-1"), colour("foreground")];
  const look = !page ? {theme: "default"} : {theme: "base", themeVariables: {
    darkMode: parseInt(page.slice(1, 3), 16) < 128, background: page, textColor: ink,
    primaryColor: colour("primary-subtle"), primaryTextColor: ink, primaryBorderColor: colour("primary"),
    secondaryColor: surface, tertiaryColor: surface, lineColor: colour("muted-foreground"),
    noteBkgColor: surface, noteTextColor: ink, noteBorderColor: colour("border"),
    ...Object.fromEntries([1, 2, 3, 4, 5].map((n) => ["pie" + n, colour("chart-" + n)])),
  }};
  const source = JSON.parse(document.getElementById("source").textContent);
  try {
    mermaid.initialize({
      startOnLoad: false, securityLevel: "strict", maxTextSize: @MAX@, suppressErrorRendering: true,
      secure: @LOCKED@, htmlLabels: false, flowchart: {htmlLabels: false}, class: {htmlLabels: false},
      ...look,
    });
    const aside = document.createElement("template");
    aside.innerHTML = (await mermaid.render("diagram", source)).svg;
    for (const link of aside.content.querySelectorAll("a, area"))
      for (const name of link.getAttributeNames())
        if (/^(.*:)?(href|ping|target)$/i.test(name)) link.removeAttribute(name);
    drawing.replaceChildren(aside.content);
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
    page = page.replace("@LOCKED@", json.dumps(LOCKED))
    return page.replace("@SOURCE@", _inert(text)).encode()

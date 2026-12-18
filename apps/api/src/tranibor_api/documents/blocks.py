# SPDX-License-Identifier: Apache-2.0
"""Markdown as a flat list of blocks, the one thing the three writers read.

CommonMark and its tables, through markdown-it. Nothing is ever fetched and nothing is hidden: raw HTML is
text, an image is its alternative text, and a link shows its address beside its words (the text may come from
a page or a ticket the assistant read, and a document travels further than the discussion).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from markdown_it import MarkdownIt
from markdown_it.token import Token

Kind = Literal["heading", "paragraph", "item", "quote", "code", "table"]
_LINKS = ("http://", "https://", "mailto:")


@dataclass(frozen=True)
class Run:
    text: str
    bold: bool = False
    italic: bool = False
    code: bool = False


@dataclass
class Block:
    kind: Kind
    runs: list[Run] = field(default_factory=list)
    #: A heading's level (1 to 6), an item's depth (from 0).
    level: int = 0
    #: An item of a numbered list: its number.
    number: int | None = None
    #: A table's rows, the header first; each cell is its runs.
    rows: list[list[list[Run]]] = field(default_factory=list)

    @property
    def text(self) -> str:
        return plain(self.runs)


def plain(runs: list[Run]) -> str:
    return "".join(r.text for r in runs)


def ink_on(colour: str) -> str:
    """White or near-black, whichever reads better on `colour` (the organisation's accent may be pale)."""
    linear = [
        c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
        for c in (int(colour[i : i + 2], 16) / 255 for i in (0, 2, 4))
    ]
    luminance = 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]
    return "FFFFFF" if 1.05 / (luminance + 0.05) >= 4.5 else "1F2328"


def xml_safe(text: str) -> str:
    """Without the control characters an Office file (XML 1.0) cannot hold."""
    return "".join(c for c in text if c in "\t\n" or (c >= " " and c not in "￾￿"))


def _runs(inline: Token) -> list[Run]:
    out: list[Run] = []
    bold = italic = 0
    links: list[tuple[str, int]] = []
    for token in inline.children or []:
        match token.type:
            case "strong_open":
                bold += 1
            case "strong_close":
                bold -= 1
            case "em_open":
                italic += 1
            case "em_close":
                italic -= 1
            case "link_open":
                links.append((str(token.attrs.get("href") or ""), len(out)))
            case "link_close":
                address, start = links.pop()
                if address.lower().startswith(_LINKS) and plain(out[start:]).strip() != address:
                    out.append(Run(f" ({address})", bold > 0, italic > 0))
            case "softbreak":
                out.append(Run(" "))
            case "hardbreak":
                out.append(Run("\n"))
            case _:
                if token.content:
                    out.append(Run(token.content, bold > 0, italic > 0, token.type == "code_inline"))
    return out


class _Reader:
    """Where the reading stands between two tokens: the open lists, quote, heading and table."""

    def __init__(self) -> None:
        self.blocks: list[Block] = []
        #: One entry per open list: the next number of an ordered one, `None` for bullets.
        self.lists: list[int | None] = []
        #: Whether the next paragraph is the first of its item (the one with the bullet).
        self.fresh = False
        self.quoted = 0
        self.heading = 0
        self.table: Block | None = None

    def read(self, token: Token) -> None:
        match token.type:
            case "bullet_list_open":
                self.lists.append(None)
            case "ordered_list_open":
                self.lists.append(int(token.attrs.get("start", 1)))
            case "bullet_list_close" | "ordered_list_close":
                self.lists.pop()
            case "list_item_open":
                self.fresh = True
            case "blockquote_open" | "blockquote_close":
                self.quoted += token.nesting
            case "heading_open":
                self.heading = int(token.tag[1:])
            case "heading_close":
                self.heading = 0
            case "table_open":
                self.table = Block("table")
                self.blocks.append(self.table)
            case "table_close":
                self.table = None
            case "tr_open" if self.table is not None:
                self.table.rows.append([])
            case "fence" | "code_block":
                self.blocks.append(Block("code", [Run(token.content.rstrip("\n"), code=True)]))
            case "inline":
                self.text(_runs(token))

    def text(self, runs: list[Run]) -> None:
        if self.table is not None:
            self.table.rows[-1].append(runs)
        elif self.heading:
            self.blocks.append(Block("heading", runs, level=self.heading))
        elif self.quoted:
            self.blocks.append(Block("quote", runs))
        elif self.lists:
            number = self.lists[-1] if self.fresh else None
            if number is not None:
                self.lists[-1] = number + 1
            kind: Kind = "item" if self.fresh else "paragraph"
            self.blocks.append(Block(kind, runs, level=len(self.lists) - 1, number=number))
            self.fresh = False
        else:
            self.blocks.append(Block("paragraph", runs))


def parse(markdown: str) -> list[Block]:
    """The blocks of `markdown`, in order."""
    reader = _Reader()
    for token in MarkdownIt("commonmark", {"html": False}).enable("table").parse(xml_safe(markdown)):
        reader.read(token)
    return reader.blocks

# SPDX-License-Identifier: Apache-2.0
"""What `tranibor-visuals` draws, before any browser (ADR 0399): the content a step wrote, read and refused
with a reason, the brand, and the HTML of each page or scene.

A carousel is a list of pages, a reel a list of scenes. Each has a `kind` that says its layout and the texts
that layout takes, all plain text: a content brings no HTML, no style, no address and no picture, so nothing a
model writes can fetch or run anything here. The brand comes from the workflow, not from the content.
"""

from __future__ import annotations

import base64
import html
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Final

from . import contrast

#: The texts each layout takes: `True` when it is required. A list is `items`, `lines` or `choices`.
PAGES: Final[dict[str, dict[str, bool]]] = {
    "cover": {"title": True, "text": False},
    "point": {"title": True, "text": False, "label": False, "note": False},
    "list": {"title": True, "items": True},
    "choice": {"title": True, "answer": True, "label": False, "text": False},
    "highlight": {"title": True, "text": False, "note": False},
    "closing": {"title": True, "text": False, "lines": False},
}
SCENES: Final[dict[str, dict[str, bool]]] = {
    "statement": {"title": True, "accented": False},
    "list": {"title": True, "items": True, "wrong": False, "result": False},
    "decision": {"title": True, "text": False, "choices": True, "chosen": True},
    "closing": {"title": True, "text": False, "link": False},
}
LISTS: Final = ("items", "lines", "choices")
#: How many pages a carousel holds: LinkedIn shows a document of one page as an image, Instagram takes 20.
CAROUSEL_PAGES: Final = (2, 20)
REEL_SCENES: Final = (1, 20)
LIST_ITEMS: Final = (1, 8)
TEXT_CHARS: Final = 400
SCENE_SECONDS: Final = (1.0, 15.0)
#: Instagram and LinkedIn take 3 seconds at least; past 90, a reel is no longer proposed to new people.
REEL_SECONDS: Final = (3.0, 90.0)
NAME_CHARS: Final = 40

_LANGUAGE: Final = re.compile(r"[a-z]{2,3}(-[A-Za-z0-9]{2,8})?")
_FENCE: Final = re.compile(r"\A\s*```[a-z]*\s*\n(.*)\n\s*```\s*\Z", re.S)
_HEX: Final = re.compile(r"#[0-9a-fA-F]{6}")
_TICK: Final = '<svg viewBox="0 0 24 24"><path d="M4 13l5 5L20 6"/></svg>'
_CROSS: Final = '<svg viewBox="0 0 24 24"><path d="M5 5l14 14M19 5L5 19"/></svg>'


class ContentError(ValueError):
    """The content or the brand cannot be drawn; the message says what to change."""


@dataclass(frozen=True)
class Brand:
    """The colours, name and logo of whoever publishes, given by the workflow (`--brand`, `--logo`)."""

    name: str = ""
    logo: str = ""
    background: str = "#14161A"
    ink: str = "#F5F5F2"
    muted: str = "#B9BDC6"
    accent: str = "#8DB8FF"
    line: str = "#3A3F4A"
    cover: tuple[str, ...] = ("#8DB8FF",)
    cover_ink: str = "#14161A"

    def css(self) -> str:
        cover = self.cover[0] if len(self.cover) == 1 else f"linear-gradient(135deg, {', '.join(self.cover)})"
        values = {
            "background": self.background,
            "ink": self.ink,
            "muted": self.muted,
            "accent": self.accent,
            "line": self.line,
            "cover": cover,
            "cover-ink": self.cover_ink,
            "cover-logo": _plain(self.cover_ink),
            "closing-logo": _plain(self.background),
        }
        return ":root{--k:1;" + "".join(f"--{name}:{value};" for name, value in values.items()) + "}"

    def mark(self) -> str:
        """The logo as an image, where no script of an SVG runs, else the name."""
        if self.logo:
            encoded = base64.b64encode(self.logo.encode()).decode("ascii")
            return f'<img class="logo" alt="{_text(self.name)}" src="data:image/svg+xml;base64,{encoded}">'
        return f"<span>{_text(self.name)}</span>"


def _plain(ink: str) -> str:
    """The logo in one shade, dark or light as the page's text is: its own colours were chosen for the
    background, and would vanish on the cover's or the closing page's."""
    dark = contrast.luminance(_rgba(ink)) < 0.18
    return "brightness(0)" if dark else "brightness(0) invert(1)"


@dataclass(frozen=True)
class Content:
    """A carousel's pages or a reel's scenes, as read."""

    title: str
    language: str
    parts: tuple[dict[str, Any], ...] = field(default=())


def _rgba(colour: str) -> contrast.Rgba:
    red, green, blue = (int(colour[i : i + 2], 16) for i in (1, 3, 5))
    return float(red), float(green), float(blue), 1.0


def brand_of(raw: str | None, logo: str | None = None) -> Brand:
    """The brand of `--brand`, a JSON object whose keys are `Brand`'s, and of `--logo`, an SVG's source;
    colours nobody could read are refused."""
    raw, logo = raw or "{}", logo or ""
    try:
        given = json.loads(raw)
    except ValueError as unreadable:
        raise ContentError(f"--brand is not JSON: {unreadable}") from None
    known = set(Brand.__dataclass_fields__) - {"logo"}
    if not isinstance(given, dict) or not set(given) <= known:
        raise ContentError(f"--brand is an object whose keys are among {', '.join(sorted(known))}")
    values: dict[str, Any] = {"logo": logo}
    for key, value in given.items():
        if key == "cover":
            colours = [value] if isinstance(value, str) else value
            if not isinstance(colours, list) or not 1 <= len(colours) <= 3:
                raise ContentError("--brand: `cover` is one colour, or a list of two or three")
            values[key] = tuple(_colour(key, colour) for colour in colours)
        elif key == "name":
            if not isinstance(value, str) or len(value) > NAME_CHARS:
                raise ContentError(f"--brand: `name` is a text of at most {NAME_CHARS} characters")
            values[key] = value
        else:
            values[key] = _colour(key, value)
    brand = Brand(**values)
    if logo and "<svg" not in logo:
        raise ContentError("--logo is the source of an SVG")
    grounds: list[tuple[str, str, tuple[str, ...]]] = [
        ("background", brand.background, ("ink", "muted", "accent")),
    ]
    grounds += [("cover", colour, ("cover_ink",)) for colour in brand.cover]
    for ground, under, inks in grounds:
        for ink in inks:
            measured = contrast.ratio(_rgba(getattr(brand, ink)), _rgba(under))
            if measured < contrast.LARGE:
                raise ContentError(
                    f"--brand: `{ink}` on `{ground}` has a contrast of {measured:.2f}:1, under "
                    f"{contrast.LARGE:g}:1"
                )
    return brand


def _colour(key: str, value: Any) -> str:
    if not isinstance(value, str) or not _HEX.fullmatch(value):
        raise ContentError(f"--brand: `{key}` is a colour written `#RRGGBB`")
    return value


def parsed(raw: str) -> dict[str, Any]:
    """The JSON object a step wrote: as such, inside a fence, or as the text of a JSON string."""
    fenced = _FENCE.match(raw)
    try:
        value = json.loads(fenced.group(1) if fenced else raw)
        if isinstance(value, str):
            return parsed(value)
    except (ValueError, RecursionError) as unreadable:
        raise ContentError(f"the content is not JSON: {unreadable}") from None
    if not isinstance(value, dict):
        raise ContentError("the content is a JSON object")
    return value


def carousel_of(raw: str) -> Content:
    return _content(parsed(raw), "pages", PAGES, CAROUSEL_PAGES)


def reel_of(raw: str) -> Content:
    content = _content(parsed(raw), "scenes", SCENES, REEL_SCENES)
    total = sum(seconds(scene) for scene in content.parts)
    low, high = REEL_SECONDS
    if not low <= total <= high:
        raise ContentError(f"the reel lasts {total:g} seconds: from {low:g} to {high:g}")
    return content


def _content(
    value: Mapping[str, Any], of: str, kinds: Mapping[str, Mapping[str, bool]], bounds: tuple[int, int]
) -> Content:
    unknown = sorted(set(value) - {"title", "language", of})
    if unknown:
        raise ContentError(f"`{unknown[0]}` is not a key of the content: title, language, {of}")
    title, language = value.get("title"), value.get("language", "en")
    if not isinstance(title, str) or not title.strip():
        raise ContentError("`title` is missing: the name of the document")
    if not isinstance(language, str) or not _LANGUAGE.fullmatch(language):
        raise ContentError("`language` is a code such as `en` or `pt-BR`")
    parts = value.get(of)
    low, high = bounds
    if not isinstance(parts, list) or not low <= len(parts) <= high:
        raise ContentError(f"`{of}` is a list of {low} to {high}")
    name = of.removesuffix("s")
    read = tuple(_part(part, f"{name} {i}", kinds) for i, part in enumerate(parts, 1))
    return Content(title.strip()[:200], language, read)


def _part(part: Any, where: str, kinds: Mapping[str, Mapping[str, bool]]) -> dict[str, Any]:
    kind = part.get("kind") if isinstance(part, dict) else None
    if not isinstance(kind, str) or kind not in kinds:
        raise ContentError(f"{where}: `kind` is one of {', '.join(kinds)}")
    takes = kinds[kind]
    timed = kinds is SCENES
    extra = sorted(set(part) - set(takes) - ({"kind", "seconds"} if timed else {"kind"}))
    if extra:
        raise ContentError(f"{where}: a `{kind}` takes no `{extra[0]}`, only {', '.join(takes)}")
    out: dict[str, Any] = {"kind": kind}
    for key, required in takes.items():
        value = part.get(key)
        if value is None or value == "":
            if required:
                raise ContentError(f"{where}: a `{kind}` needs `{key}`")
            continue
        out[key] = _value(key, value, where)
    if timed:
        out["seconds"] = seconds({**part, "kind": kind}, where)
    if kind == "decision" and (len(out["choices"]) != 2 or out["chosen"] not in out["choices"]):
        raise ContentError(f"{where}: `choices` are two texts, and `chosen` is one of them")
    if "wrong" in out and out["wrong"] not in out["items"]:
        raise ContentError(f"{where}: `wrong` is one of the `items`")
    return out


def _value(key: str, value: Any, where: str) -> Any:
    if key == "accented":
        if not isinstance(value, bool):
            raise ContentError(f"{where}: `accented` is true or false")
        return value
    if key in LISTS:
        low, high = LIST_ITEMS
        if not isinstance(value, list) or not low <= len(value) <= high:
            raise ContentError(f"{where}: `{key}` is a list of {low} to {high} texts")
        return [_value("", item, f"{where}, `{key}`") for item in value]
    if isinstance(value, int) and not isinstance(value, bool):
        value = str(value)  # a page's label is often its number
    if not isinstance(value, str) or not value.strip() or len(value) > TEXT_CHARS:
        raise ContentError(
            f"{where}: {f'`{key}`' if key else 'each'} is a text of 1 to {TEXT_CHARS} characters"
        )
    return value.strip()


def seconds(scene: Mapping[str, Any], where: str = "scene") -> float:
    """How long a scene lasts: what it says, else the time to read it."""
    given = scene.get("seconds")
    low, high = SCENE_SECONDS
    if given is None:
        rows = len(scene.get("items") or scene.get("choices") or ())
        return min(high, 2.6 + 0.8 * rows)
    if isinstance(given, bool) or not isinstance(given, int | float) or not low <= given <= high:
        raise ContentError(f"{where}: `seconds` is a number from {low:g} to {high:g}")
    return float(given)


def _text(value: str, language: str = "") -> str:
    """The text escaped; in French, the spaces its punctuation takes do not break a line."""
    out = html.escape(value)
    if language.partition("-")[0] == "fr":
        out = re.sub(r" (?=[?!:;»%])", "\u00a0", out).replace("« ", "«\u00a0")
    return out


def _tag(tag: str, value: str | None, language: str, css: str = "") -> str:
    if not value:
        return ""
    return f"<{tag}{f' class="{css}"' if css else ''}>{_text(value, language)}</{tag}>"


def _rows(values: list[str], language: str) -> str:
    return "<ul>" + "".join(_tag("li", value, language) for value in values) + "</ul>"


def _row(value: str, language: str, *, wrong: bool, later: bool) -> str:
    """A line of a reel's list, with its tick or its cross; one that comes later keeps its place."""
    css = f"{'wrong' if wrong else 'right'}{' later' if later else ''}"
    return f'<li class="{css}">{_CROSS if wrong else _TICK}<span>{_text(value, language)}</span></li>'


def _page(part: Mapping[str, Any], language: str) -> str:
    kind = part["kind"]
    title = _tag("h1" if kind == "cover" else "h2", part["title"], language)
    label = part.get("label", "")
    number = "label number" if label.isdigit() and len(label) <= 2 else "label"
    soft = "soft" if kind in ("point", "choice") else ""
    text = _tag("p", part.get("text"), language, soft)
    note = _tag("p", part.get("note"), language, "note")
    if kind == "list":
        return title + _rows(part["items"], language)
    if kind == "choice":
        answer = _tag("p", part["answer"], language, "answer")
        return _tag("p", label, language, "soft") + title + answer + text
    if kind == "closing":
        lines = "\n".join(_text(line, language) for line in part.get("lines", []))
        return title + text + (f"<pre>{lines}</pre>" if lines else "")
    return _tag("p", label, language, number) + title + text + note


def _document(content: Content, brand: Brand, styles: str, body: str) -> str:
    return (
        f'<!doctype html><html lang="{content.language}"><head><meta charset="utf-8">'
        f"<title>{_text(content.title)}</title><style>{brand.css()}{styles}</style></head>"
        f"<body>{body}</body></html>"
    )


def carousel_html(content: Content, brand: Brand, styles: str) -> str:
    """One document, a section per page: what is printed as the PDF, and drawn page by page."""
    count = len(content.parts)
    pages = "".join(
        f'<section class="page {part["kind"]}"><div class="body">{_page(part, content.language)}</div>'
        f'<div class="foot">{brand.mark()}<span>{f"{i} / {count}" if i > 1 else "→"}</span></div></section>'
        for i, part in enumerate(content.parts, 1)
    )
    return _document(content, brand, styles, pages)


def frames(scene: Mapping[str, Any], language: str) -> list[tuple[str, float]]:
    """A scene's successive pictures and how long each stays: a list's rows come one after the other, then its
    result; the choice of a decision is pressed at the end. Everything is laid out from the first picture, so
    nothing moves."""
    kind, lasts = scene["kind"], scene["seconds"]
    title = _tag("h1", scene["title"], language)

    def scene_of(rest: str) -> str:
        accented = " accented" if scene.get("accented") else ""
        return f'<section class="scene {kind}{accented}"><div class="body">{title}{rest}</div></section>'

    if kind == "decision":

        def buttons(pressed: str) -> str:
            chosen = scene["chosen"]
            spans = "".join(
                _tag("span", choice, language, f"chosen{pressed}" if choice == chosen else "")
                for choice in scene["choices"]
            )
            return _tag("p", scene.get("text"), language) + f'<div class="choices">{spans}</div>'

        return [(scene_of(buttons("")), lasts * 0.6), (scene_of(buttons(" pressed")), lasts * 0.4)]
    if kind == "list":
        items, result = scene["items"], scene.get("result")
        steps = len(items) + (1 if result else 0)
        out = []
        for shown in range(steps + 1):
            rows = "".join(
                _row(item, language, wrong=item == scene.get("wrong"), later=i >= shown)
                for i, item in enumerate(items)
            )
            late = " later" if shown <= len(items) else ""
            end = _tag("p", result, language, f"result{late}")
            out.append((scene_of(f"<ul>{rows}</ul>{end}"), lasts * (0.2 if shown == 0 else 0.8 / steps)))
        return out
    return [
        (
            scene_of(_tag("p", scene.get("text"), language) + _tag("p", scene.get("link"), language, "link")),
            lasts,
        )
    ]


def reel_html(content: Content, brand: Brand, styles: str, body: str) -> str:
    return _document(content, brand, styles, body)

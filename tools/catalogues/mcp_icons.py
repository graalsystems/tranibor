"""The logos of the MCP catalogue: fetched once by a maintainer, normalised, committed (ADR 0065).

A logo is the vendor's own, taken from a place the vendor controls, in this order:

1. the `icons` the server publishes in the official MCP Registry (SEP-973);
2. the vendor's domain, from the reviewed vendor map: `/apple-touch-icon.png`, then `/favicon.svg`,
   then `/favicon.ico` (bare domain, then `www.`);
3. the icons the vendor's home page links (`<link rel="icon">`, `apple-touch-icon`), largest first;
4. the avatar of the GitHub organisation that publishes the server, for an official or reference
   entry only (a person's avatar is a photo, and a community server's owner is not the vendor).

The browser never fetches a third party: the bytes are normalised here (a raster fitted into a 64×64
PNG, an SVG rebuilt from an allowlist of elements and attributes, scripts, styles, event handlers
and external references dropped), written under `tranibor_core/mcp_catalogue/icons/<id>.<ext>` and
served by the API. `icons.lock.yaml` records each file's source and digest, so the replay that CI
runs checks the files without the network. An entry without a usable logo gets none; the console
draws its initials.
"""

from __future__ import annotations

import hashlib
import io
import re
import urllib.parse
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import httpx
import yaml
from lxml import etree
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
ICON_DIR = ROOT / "packages" / "core" / "src" / "tranibor_core" / "mcp_catalogue" / "icons"
LOCK = ROOT / "tools" / "catalogues" / "mcp" / "icons.lock.yaml"
SIZE = 64
#: The smallest raster worth showing: a 16-pixel favicon blown up to 64 is a smudge.
MIN_SIDE = 32
MAX_BYTES = 512 * 1024
MAX_SVG = 64 * 1024
SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
#: What an icon may be made of. Anything else (script, foreignObject, image, style, animate…) goes.
SVG_ELEMENTS = frozenset(
    {
        "svg", "g", "path", "circle", "ellipse", "rect", "line", "polyline", "polygon", "defs",
        "linearGradient", "radialGradient", "stop", "clipPath", "mask", "use", "symbol", "title",
    }
)  # fmt: skip
SVG_ATTRIBUTES = frozenset(
    {
        "id", "viewBox", "width", "height", "x", "y", "x1", "y1", "x2", "y2", "cx", "cy", "r", "rx", "ry",
        "d", "points", "fill", "fill-rule", "fill-opacity", "stroke", "stroke-width", "stroke-linecap",
        "stroke-linejoin", "stroke-miterlimit", "stroke-opacity", "stroke-dasharray", "opacity",
        "transform", "clip-path", "clip-rule", "mask", "offset", "stop-color", "stop-opacity",
        "gradientUnits", "gradientTransform", "spreadMethod", "fx", "fy", "preserveAspectRatio",
        "maskUnits", "clipPathUnits", "href", "version",
    }
)  # fmt: skip
_URL_REF = re.compile(r"url\(\s*([^)]*)\)", re.I)


class IconRefusedError(ValueError):
    """The bytes are not an icon this catalogue will serve."""


def _local_reference(value: str) -> bool:
    """`url(#grad)` and `#shape` stay; anything that names another resource does not."""
    for match in _URL_REF.finditer(value):
        if not match.group(1).strip("'\" ").startswith("#"):
            return False
    return "javascript:" not in value.lower() and "data:" not in value.lower()


def _kept_attributes(node: Any) -> dict[str, str]:
    """The attributes of an SVG node the allowlist keeps, with only local references."""
    kept: dict[str, str] = {}
    for name, value in node.attrib.items():
        qname = etree.QName(name)
        local = qname.localname
        allowed = local in SVG_ATTRIBUTES and not local.lower().startswith("on")
        if not allowed or qname.namespace not in (None, XLINK_NS):
            continue
        if (local == "href" and not value.startswith("#")) or not _local_reference(value):
            continue
        kept[local] = value
    return kept


def _rebuild(node: Any) -> Any:
    """A copy of an SVG node made only of allowed elements and attributes."""
    tag = etree.QName(node).localname
    clean = etree.Element(f"{{{SVG_NS}}}{tag}", nsmap={None: SVG_NS} if tag == "svg" else None)
    for key, value in _kept_attributes(node).items():
        clean.set(key, value)
    for child in node:
        if isinstance(child.tag, str) and etree.QName(child).localname in SVG_ELEMENTS:
            clean.append(_rebuild(child))
    if tag == "title" and node.text:
        clean.text = node.text[:200]
    return clean


_SHAPES = frozenset({"path", "circle", "rect", "polygon", "ellipse"})


def sanitize_svg(content: bytes) -> bytes:
    """An SVG rebuilt from the allowlist, or `IconRefusedError`."""
    if len(content) > MAX_SVG:
        raise IconRefusedError("an SVG over 64 KiB")
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)
    try:
        root = etree.fromstring(content, parser)
    except etree.XMLSyntaxError as error:
        raise IconRefusedError(f"not XML: {error}") from error
    if etree.QName(root).localname != "svg":
        raise IconRefusedError("the root is not <svg>")

    clean_root = _rebuild(root)
    if "viewBox" not in clean_root.attrib:
        width, height = clean_root.get("width"), clean_root.get("height")
        if not (width and height):
            raise IconRefusedError("an SVG with neither viewBox nor size")
        clean_root.set("viewBox", f"0 0 {re.sub(r'[^0-9.]', '', width)} {re.sub(r'[^0-9.]', '', height)}")
    if not any(
        etree.QName(e).localname in {"path", "circle", "rect", "polygon", "ellipse"}
        for e in clean_root.iter()
    ):
        raise IconRefusedError("an SVG that draws nothing")
    return bytes(etree.tostring(clean_root, xml_declaration=False, encoding="utf-8"))


def raster_to_png(content: bytes) -> bytes:
    """A raster (PNG, ICO, JPEG, WebP, GIF) fitted into a transparent 64×64 PNG, or `IconRefusedError`."""
    try:
        with Image.open(io.BytesIO(content)) as opened:
            if opened.format == "ICO":
                sizes = sorted(opened.info.get("sizes", [opened.size]), key=lambda s: s[0] * s[1])
                opened.size = sizes[-1]  # type: ignore[misc]  # how Pillow picks an ICO frame
            image = opened.convert("RGBA")
    except Exception as error:
        raise IconRefusedError(f"not an image: {type(error).__name__}") from error
    if min(image.size) < MIN_SIDE:
        raise IconRefusedError(f"too small ({image.size[0]}x{image.size[1]})")
    alpha = image.getchannel("A")
    if alpha.getextrema()[1] == 0:
        raise IconRefusedError("fully transparent")
    image.thumbnail((SIZE, SIZE), Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    canvas.paste(image, ((SIZE - image.width) // 2, (SIZE - image.height) // 2))
    out = io.BytesIO()
    canvas.save(out, format="PNG", optimize=True)
    return out.getvalue()


def normalise(content: bytes, content_type: str, url: str) -> tuple[bytes, str]:
    """The icon's bytes as served, and their extension."""
    looks_svg = "svg" in content_type or urllib.parse.urlparse(url).path.endswith(".svg")
    if looks_svg or content.lstrip()[:5] in (b"<svg ", b"<?xml"):
        return sanitize_svg(content), "svg"
    return raster_to_png(content), "png"


def candidate_urls(
    entry: dict[str, Any], record: dict[str, Any] | None, vendor: dict[str, Any] | None
) -> list[str]:
    """Where to look for an entry's logo, best first."""
    urls: list[str] = []
    icons = (record or {}).get("server", {}).get("icons") or []
    https = [i for i in icons if str(i.get("src", "")).startswith("https://")]
    # An icon drawn for a dark background (SEP-973 `theme: dark`) vanishes on the console's light tile.
    https.sort(
        key=lambda i: (
            1 if i.get("theme") == "dark" else 0,
            0 if "svg" in str(i.get("mimeType", "")) else 1,
            -_largest(i.get("sizes")),
        )
    )
    urls += [str(i["src"]) for i in https]
    for domain in vendor_domains(vendor):
        for host in (domain, f"www.{domain}"):
            urls.append(f"https://{host}/apple-touch-icon.png")
        for host in (domain, f"www.{domain}"):
            urls += [f"https://{host}/favicon.svg", f"https://{host}/favicon.ico"]
    repo = entry.get("repo")
    if repo and (entry.get("official") or entry.get("reference")):
        owner = urllib.parse.urlparse(str(repo)).path.strip("/").split("/")[0]
        urls.append(f"https://github.com/{owner}.png?size=128")
    return list(dict.fromkeys(urls))


def vendor_domains(vendor: dict[str, Any] | None) -> list[str]:
    """The vendor map's domains, `icon_domain` first when the reviewed map names one."""
    domains = [str(d) for d in (vendor or {}).get("domains", []) if "." in str(d)]
    first = (vendor or {}).get("icon_domain")
    return [str(first), *[d for d in domains if d != first]] if first else domains


class _IconLinks(HTMLParser):
    """The `href` and `sizes` of every icon a page links in its head."""

    def __init__(self) -> None:
        super().__init__()
        self.links: list[tuple[str, int]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "link":
            return
        found = {k.lower(): (v or "") for k, v in attrs}
        rel = found.get("rel", "").lower().split()
        if found.get("href") and ({"icon", "apple-touch-icon", "apple-touch-icon-precomposed"} & set(rel)):
            svg = found["href"].split("?")[0].endswith(".svg") or "svg" in found.get("type", "")
            self.links.append((found["href"], 10_000 if svg else _largest(found.get("sizes", "").split())))


def linked_icons(html: str, base: str) -> list[str]:
    """The icons a home page links, absolute and over TLS, largest (or SVG) first."""
    parser = _IconLinks()
    try:
        parser.feed(html[:400_000])
    except Exception:
        return []
    ordered = sorted(parser.links, key=lambda link: -link[1])
    urls = [urllib.parse.urljoin(base, href) for href, _ in ordered]
    return [u for u in urls if u.startswith("https://")]


def _largest(sizes: Any) -> int:
    best = 0
    for size in sizes or []:
        if match := re.fullmatch(r"(\d+)x(\d+)", str(size)):
            best = max(best, int(match.group(1)))
        elif str(size) == "any":
            best = max(best, 10_000)
    return best


def fetch_icon(client: httpx.Client, urls: list[str]) -> tuple[bytes, str, str] | None:
    """The first URL that yields an icon: (bytes as served, extension, source URL)."""
    for url in urls:
        try:
            response = client.get(url)
        except httpx.HTTPError:
            continue
        if response.status_code != 200 or not response.content or len(response.content) > MAX_BYTES:
            continue
        if "text/html" in response.headers.get("content-type", ""):
            continue  # a soft 404
        try:
            data, ext = normalise(response.content, response.headers.get("content-type", ""), url)
        except IconRefusedError:
            continue
        return data, ext, url
    return None


def _home_page_icons(client: httpx.Client, vendor: dict[str, Any] | None) -> list[str]:
    urls: list[str] = []
    for domain in vendor_domains(vendor)[:1]:
        for base in (f"https://{domain}/", f"https://www.{domain}/"):
            try:
                response = client.get(base)
            except httpx.HTTPError:
                continue
            if response.status_code == 200 and "html" in response.headers.get("content-type", ""):
                urls += linked_icons(response.text, str(response.url))
                break
    return urls


def record_icons(
    entries: list[dict[str, Any]],
    registry: dict[str, dict[str, Any] | None],
    vendors: dict[str, Any],
    only: set[str] | None = None,
) -> dict[str, dict[str, str]]:
    """Fetch the entries' logos, write the files, and return the lock (a maintainer, with network).

    With `only`, those entries are fetched again and every other one keeps its recorded logo."""
    ICON_DIR.mkdir(parents=True, exist_ok=True)
    lock = {k: v for k, v in read_lock().items() if only is not None and k not in only}
    for stale in ICON_DIR.glob("*.*"):
        if stale.name not in {v["file"] for v in lock.values()}:
            stale.unlink()
    browser = (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36"
    )
    with httpx.Client(timeout=15, follow_redirects=True, headers={"User-Agent": browser}) as client:
        for entry in entries:
            if only is not None and entry["id"] not in only:
                continue
            record = registry.get(entry["registry_name"]) if entry.get("registry_name") else None
            vendor = vendors.get(entry["id"])
            urls = candidate_urls(entry, record, vendor)
            found = fetch_icon(client, urls[:-1] if _is_avatar(urls) else urls)
            if found is None:
                found = fetch_icon(
                    client, _home_page_icons(client, vendor) + (urls[-1:] if _is_avatar(urls) else [])
                )
            if found is None:
                continue
            data, ext, source = found
            name = f"{entry['id']}.{ext}"
            (ICON_DIR / name).write_bytes(data)
            lock[entry["id"]] = {"file": name, "source": source, "sha256": hashlib.sha256(data).hexdigest()}
    write_lock(lock)
    return lock


def _is_avatar(urls: list[str]) -> bool:
    return bool(urls) and urls[-1].startswith("https://github.com/")


def read_lock() -> dict[str, dict[str, str]]:
    if not LOCK.exists():
        return {}
    raw = yaml.safe_load(LOCK.read_text(encoding="utf-8")) or {}
    return {str(k): dict(v) for k, v in raw.get("icons", {}).items()}


def write_lock(lock: dict[str, dict[str, str]]) -> None:
    header = (
        "# Written by `build_mcp_catalogue --record` (tools/catalogues/mcp_icons.py): where each logo\n"
        "# under tranibor_core/mcp_catalogue/icons/ came from, and its digest. Do not edit by hand.\n"
    )
    body = yaml.safe_dump({"icons": dict(sorted(lock.items()))}, sort_keys=True, width=200)
    LOCK.write_text(header + body, encoding="utf-8")


def check_files(lock: dict[str, dict[str, str]], ids: set[str]) -> list[str]:
    """What is wrong between the lock and the files: missing, altered, orphaned, or for no entry."""
    problems: list[str] = []
    for entry_id, item in sorted(lock.items()):
        path = ICON_DIR / item["file"]
        if entry_id not in ids:
            problems.append(f"{item['file']}: no entry `{entry_id}` in the catalogue")
        if not re.fullmatch(rf"{re.escape(entry_id)}\.(svg|png)", item["file"]):
            problems.append(f"{item['file']}: an icon is named after its entry")
        if not path.exists():
            problems.append(f"{item['file']}: missing")
        elif hashlib.sha256(path.read_bytes()).hexdigest() != item["sha256"]:
            problems.append(f"{item['file']}: differs from its recorded digest")
    files = {p.name for p in ICON_DIR.glob("*.*")} if ICON_DIR.exists() else set()
    for orphan in sorted(files - {i["file"] for i in lock.values()}):
        problems.append(f"{orphan}: not in icons.lock.yaml")
    return problems

# SPDX-License-Identifier: Apache-2.0
"""An organisation's own `.xlsx`, which a workbook export is written in (S95-22, ADR 0295 §15).

The template lends its design, never its content. Its theme, fonts, named styles and cell styles stay in
the workbook; its sheets go, and the export's sheets take their place. Its FIRST worksheet says the rest:
the style of cell A1 (font, fill, border, alignment) dresses every table's header row, that of A2 every body
cell, and its page setup, margins, print options and header and footer, with the pictures the header shows
(a logo), go on every sheet the export writes. The columns keep the export's own widths.

openpyxl reads the header and footer's text but drops their pictures (a `legacyDrawingHF`, a VML drawing and
its images): `carry_header_pictures` copies them from the template into the written workbook.
"""

from __future__ import annotations

import io
import posixpath
import re
import zipfile
from copy import copy
from dataclasses import dataclass, replace
from typing import Any

from openpyxl import load_workbook
from openpyxl.styles import Alignment

from .errors import DocumentError
from .template import open_template

_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PACKAGE = "http://schemas.openxmlformats.org/package/2006/relationships"
_TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"
_VML = "application/vnd.openxmlformats-officedocument.vmlDrawing"
#: The relationship a written sheet gets to its copy of the header's drawing.
_PICTURES_ID = "rIdHeaderFooterPictures"
#: A VML attribute that names a file elsewhere (a scheme, a share, a host) instead of a part of the package.
_REMOTE = re.compile(rb"""(?:src|href)\s*=\s*["']\s*(?:[a-z][a-z0-9+.-]*:|\\\\|//)""", re.I)
#: The page setup a sheet takes; never `id`, the template's printer settings, which are not carried.
_PAGE_SETUP = (
    "orientation",
    "paperSize",
    "scale",
    "fitToHeight",
    "fitToWidth",
    "firstPageNumber",
    "useFirstPageNumber",
    "paperHeight",
    "paperWidth",
    "pageOrder",
    "usePrinterDefaults",
    "blackAndWhite",
    "draft",
    "cellComments",
    "errors",
    "horizontalDpi",
    "verticalDpi",
    "copies",
)


@dataclass(frozen=True)
class Look:
    """What a cell of the template lends: None leaves the workbook's default."""

    font: Any = None
    fill: Any = None
    border: Any = None
    alignment: Any = None


@dataclass(frozen=True)
class Design:
    header: Look
    body: Look
    page_setup: dict[str, Any]
    fit: Any
    print_options: Any
    margins: Any
    header_footer: Any


def _lent(sheet: Any, row: int) -> Look | None:
    """The style of the row's first cell, or of the row itself when Excel styled the whole row; None when
    neither has one of its own."""
    cell = sheet._cells.get((row, 1))
    styled = cell if cell is not None and cell.has_style else None
    if styled is None and row in sheet.row_dimensions and sheet.row_dimensions[row].has_style:
        styled = sheet.row_dimensions[row]
    if styled is None:
        return None
    return Look(copy(styled.font), copy(styled.fill), copy(styled.border), copy(styled.alignment))


def opened(template: bytes) -> tuple[Any, Design]:
    """The template's workbook emptied of its sheets and names, and the design its first worksheet gives."""
    workbook = open_template(template, ".xlsx", lambda file: load_workbook(file, keep_links=False))
    if workbook.template:
        raise DocumentError("the template is not an Excel workbook: save it as a `.xlsx` file")
    if not workbook.worksheets:
        raise DocumentError("the template has no worksheet to take a design from")
    first = workbook.worksheets[0]
    header = _lent(first, 1)
    body = _lent(first, 2)
    if body is None:
        # The header without its fill; with no header either, the plain export's body.
        body = replace(header, fill=None) if header is not None else Look()
    if header is None:
        # The plain export's header, without the accent: the template is the design.
        bold = copy(workbook._fonts[0])
        bold.b = True
        header = Look(font=bold)
    design = Design(
        header=header,
        body=body,
        page_setup={name: getattr(first.page_setup, name) for name in _PAGE_SETUP},
        fit=copy(first.sheet_properties.pageSetUpPr),
        print_options=copy(first.print_options),
        margins=copy(first.page_margins),
        header_footer=copy(first.HeaderFooter),
    )
    for sheet in list(workbook._sheets):
        workbook.remove(sheet)
    workbook.defined_names.clear()  # they name the template's cells, which are gone
    workbook.properties.lastModifiedBy = None
    workbook.properties.description = None
    return workbook, design


def dress(cell: Any, look: Look, *, wrap: bool) -> None:
    """The template's look on one cell; a long text wraps, as in the plain export."""
    if look.font is not None:
        cell.font = look.font
    if look.fill is not None:
        cell.fill = look.fill
    if look.border is not None:
        cell.border = look.border
    alignment = copy(look.alignment) if look.alignment is not None else Alignment(vertical="top")
    if wrap:
        alignment.wrap_text = True
    cell.alignment = alignment


def lend_print_settings(sheet: Any, design: Design) -> None:
    for name, value in design.page_setup.items():
        setattr(sheet.page_setup, name, value)
    sheet.sheet_properties.pageSetUpPr = copy(design.fit)
    sheet.print_options = copy(design.print_options)
    sheet.page_margins = copy(design.margins)
    sheet.HeaderFooter = copy(design.header_footer)


def finish(workbook: Any) -> None:
    """The first sheet opens first, whatever tab the template opened on."""
    workbook.active = 0
    for view in workbook.views:
        view.firstSheet = 0
        view.activeTab = 0


# ───────────────────────────── the header's pictures, which openpyxl drops ─────────────────────────────


def _xml(data: bytes) -> Any:
    from lxml import etree

    return etree.fromstring(data, etree.XMLParser(resolve_entities=False, no_network=True))


def _rels_of(part: str) -> str:
    folder, name = posixpath.split(part)
    return posixpath.join(folder, "_rels", f"{name}.rels")


def _relationships(package: zipfile.ZipFile, part: str) -> dict[str, tuple[str, str | None]]:
    """The relationships of `part`, by id: their type and the part they reach, None for one outside."""
    rels = _rels_of(part)
    if rels not in package.namelist():
        return {}
    found: dict[str, tuple[str, str | None]] = {}
    for link in _xml(package.read(rels)):
        target = str(link.get("Target") or "")
        if str(link.get("TargetMode") or "").lower() == "external":
            reached = None
        elif target.startswith("/"):
            reached = target[1:]
        else:
            reached = posixpath.normpath(posixpath.join(posixpath.dirname(part), target))
        found[str(link.get("Id"))] = (str(link.get("Type") or ""), reached)
    return found


def _worksheets(package: zipfile.ZipFile) -> list[str]:
    """The worksheet parts of a workbook, in the order of its tabs."""
    office = [p for kind, p in _relationships(package, "").values() if kind.endswith("/officeDocument") and p]
    if not office:
        return []
    book = office[0]
    reached = _relationships(package, book)
    parts = []
    for sheet in _xml(package.read(book)).iter(f"{{{_MAIN}}}sheet"):
        kind, part = reached.get(str(sheet.get(f"{{{_OFFICE}}}id")), ("", None))
        if kind.endswith("/worksheet") and part:
            parts.append(part)
    return parts


def _content_type(package: zipfile.ZipFile, part: str) -> str | None:
    types = _xml(package.read("[Content_Types].xml"))
    for override in types.iter(f"{{{_TYPES}}}Override"):
        if str(override.get("PartName") or "").lower() == f"/{part}".lower():
            return str(override.get("ContentType"))
    extension = posixpath.splitext(part)[1].lstrip(".").lower()
    for default in types.iter(f"{{{_TYPES}}}Default"):
        if str(default.get("Extension") or "").lower() == extension:
            return str(default.get("ContentType"))
    return None


def _remote(what: str) -> DocumentError:
    return DocumentError(
        f"the template links to something outside the file (`{what}`): whoever opens an export would fetch "
        "it; embed it instead"
    )


@dataclass(frozen=True)
class _Pictures:
    vml: bytes
    #: The drawing's relationship ids, each with the picture's extension, bytes and content type.
    images: dict[str, tuple[str, bytes, str]]


def _header_pictures(package: zipfile.ZipFile) -> _Pictures | None:
    """The drawing the template's first worksheet shows in its header and footer, with its pictures."""
    names = set(package.namelist())
    sheets = _worksheets(package)
    if not sheets:
        return None
    hf = _xml(package.read(sheets[0])).find(f"{{{_MAIN}}}legacyDrawingHF")
    if hf is None:
        return None
    _, drawing = _relationships(package, sheets[0]).get(str(hf.get(f"{{{_OFFICE}}}id")), ("", None))
    if drawing is None or drawing not in names:
        return None
    vml = package.read(drawing)
    if _REMOTE.search(vml):
        raise _remote("picture")
    images: dict[str, tuple[str, bytes, str]] = {}
    for rid, (kind, image) in _relationships(package, drawing).items():
        if image is None:
            raise _remote(kind.rsplit("/", 1)[-1])
        content_type = _content_type(package, image) if image in names else None
        if content_type is None:
            return None  # a picture Excel could not show: the header keeps its text alone
        images[rid] = (posixpath.splitext(image)[1].lower(), package.read(image), content_type)
    return _Pictures(vml, images)


def carry_header_pictures(template: bytes, written: bytes) -> bytes:
    """`written` with the pictures of the template's header and footer on each of its sheets: a copy of the
    drawing per sheet, the pictures once. Unchanged when the template's header shows none."""
    from lxml import etree

    with zipfile.ZipFile(io.BytesIO(template)) as source:
        pictures = _header_pictures(source)
    if pictures is None:
        return written
    out = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(written)) as package,
        zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as result,
    ):
        sheets = _worksheets(package)
        changed: dict[str, bytes] = {}
        added: dict[str, bytes] = {}
        media: dict[str, str] = {}
        defaults = {"vml": _VML}
        for rid, (extension, data, content_type) in pictures.images.items():
            media[rid] = f"xl/media/headerFooter{len(media) + 1}{extension}"
            added[media[rid]] = data
            defaults[extension.lstrip(".")] = content_type
        for n, sheet in enumerate(sheets, start=1):
            drawing = f"xl/drawings/vmlDrawingHeaderFooter{n}.vml"
            added[drawing] = pictures.vml
            added[_rels_of(drawing)] = _rels_xml(
                {
                    rid: (f"{_OFFICE}/image", f"../media/{posixpath.basename(part)}")
                    for rid, part in media.items()
                }
            )
            root = _xml(package.read(sheet))
            element = etree.Element(f"{{{_MAIN}}}legacyDrawingHF", nsmap={"r": _OFFICE})
            element.set(f"{{{_OFFICE}}}id", _PICTURES_ID)
            # Last: what CT_Worksheet puts after it (a table, a control, an `extLst`) the export never writes.
            root.append(element)
            changed[sheet] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
            rels = _rels_of(sheet)
            link = (f"{_OFFICE}/vmlDrawing", f"../drawings/{posixpath.basename(drawing)}")
            if rels in package.namelist():
                changed[rels] = _with_relationship(package.read(rels), _PICTURES_ID, link)
            else:
                added[rels] = _rels_xml({_PICTURES_ID: link})
        changed["[Content_Types].xml"] = _with_defaults(package.read("[Content_Types].xml"), defaults)
        for item in package.infolist():
            result.writestr(item, changed.get(item.filename, package.read(item)))
        for name, data in added.items():
            result.writestr(name, data)
    return out.getvalue()


def _rels_xml(links: dict[str, tuple[str, str]]) -> bytes:
    from lxml import etree

    root = etree.Element(f"{{{_PACKAGE}}}Relationships", nsmap={None: _PACKAGE})
    for rid, (kind, target) in links.items():
        etree.SubElement(root, f"{{{_PACKAGE}}}Relationship", Id=rid, Type=kind, Target=target)
    return bytes(etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True))


def _with_relationship(data: bytes, rid: str, link: tuple[str, str]) -> bytes:
    from lxml import etree

    root = _xml(data)
    etree.SubElement(root, f"{{{_PACKAGE}}}Relationship", Id=rid, Type=link[0], Target=link[1])
    return bytes(etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True))


def _with_defaults(data: bytes, defaults: dict[str, str]) -> bytes:
    from lxml import etree

    root = _xml(data)
    known = {str(d.get("Extension") or "").lower() for d in root.iter(f"{{{_TYPES}}}Default")}
    for extension, content_type in defaults.items():
        if extension not in known:
            # A `Default` comes before every `Override` (CT_Types).
            root.insert(
                0, etree.Element(f"{{{_TYPES}}}Default", Extension=extension, ContentType=content_type)
            )
    return bytes(etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True))

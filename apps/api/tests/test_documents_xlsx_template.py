# SPDX-License-Identifier: Apache-2.0
"""An organisation's own `.xlsx` dresses a workbook export (S95-22, ADR 0295 §15).

The template's theme, styles and print settings stay, its sheets go; its first worksheet's cells A1 and A2
dress the header and the body of every table, and its page setup and header, pictures included, go on every
sheet. Without a template the workbook is the plain one, to the byte.
"""

from __future__ import annotations

import hashlib
import io
import zipfile
from typing import Any

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, NamedStyle, PatternFill, Side
from openpyxl.workbook.defined_name import DefinedName
from tranibor_api.documents.errors import DocumentError
from tranibor_api.documents.render import TEMPLATED, render, render_in_child
from tranibor_api.documents.template import check, check_in_child

ACCENT = "0F766E"
OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
TABLES = (
    "# Figures\n\n| Year | Note |\n|---|---|\n| 2025 | "
    + "long " * 20
    + "|\n| 007 | =1+1 |\n\n# More\n\n| C |\n|---|\n| 2.5 |\n"
)
#: A PNG's first bytes: the picture is carried, never opened.
LOGO = b"\x89PNG\r\n\x1a\n" + b"northwind-logo" * 8
#: The plain workbook's parts (all but `docProps/`, which hold the time) on `main` before S95-22: when it
#: changes, an un-templated export is laid out differently and `RENDERER_VERSION` is raised with it.
PLAIN_DIGEST = "7040c3cfb3a6e6046f53271cff8b83212cc6037eb60812b622b1482a12531840"


def _saved(workbook: Any) -> bytes:
    out = io.BytesIO()
    workbook.save(out)
    return out.getvalue()


def _with_parts(data: bytes, parts: dict[str, bytes]) -> bytes:
    """The package with these parts replaced or added."""
    out = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(data)) as source,
        zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as written,
    ):
        for part in source.namelist():
            if part not in parts:
                written.writestr(part, source.read(part))
        for part, content in parts.items():
            written.writestr(part, content)
    return out.getvalue()


def _part(data: bytes, name: str) -> bytes:
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        return package.read(name)


def _book(*, header: bool = True, body: bool = True) -> bytes:
    """A workbook as a company would make one: a styled header and body cell, a landscape page with its
    margins, a header and footer, a named style and a theme of its own, and sheets of stale content."""
    workbook = Workbook()
    cover = workbook.active
    cover.title = "Cover"
    if header:
        cover["A1"] = "Header"
        cover["A1"].font = Font(name="Arial", bold=True, color="FFFFFF")
        cover["A1"].fill = PatternFill("solid", fgColor="112233")
        cover["A1"].border = Border(bottom=Side(style="medium", color="445566"))
        cover["A1"].alignment = Alignment(horizontal="center", vertical="center")
    if body:
        cover["A2"] = "STALE BODY"
        cover["A2"].font = Font(name="Georgia", size=9, italic=True)
        cover["A2"].border = Border(bottom=Side(style="thin"))
        cover["A2"].alignment = Alignment(vertical="top", indent=1)
    cover.page_setup.orientation = "landscape"
    cover.page_setup.paperSize = cover.PAPERSIZE_A4
    cover.page_setup.fitToWidth = 1
    cover.sheet_properties.pageSetUpPr.fitToPage = True
    cover.page_margins.left = 1.5
    cover.page_margins.top = 1.25
    cover.print_options.gridLines = True
    cover.oddHeader.center.text = "Confidential"
    cover.oddFooter.right.text = "Page &P of &N"
    cover.column_dimensions["A"].width = 99
    workbook.add_named_style(NamedStyle(name="Northwind Note", font=Font(name="Arial", size=8)))
    workbook.create_sheet("Data")["A1"] = "STALE SHEET"
    workbook.defined_names.add(DefinedName("StaleTotal", attr_text="Data!$A$1"))
    workbook.active = 1
    data = _saved(workbook)
    theme = _part(data, "xl/theme/theme1.xml").replace(b'name="Office Theme"', b'name="Northwind Theme"', 1)
    return _with_parts(data, {"xl/theme/theme1.xml": theme})


def _with_logo(data: bytes, *, source: str = 'o:relid="rId1"') -> bytes:
    """`data` whose first sheet shows a picture at the left of its header, as Excel stores one."""
    workbook = load_workbook(io.BytesIO(data))
    workbook.worksheets[0].oddHeader.left.text = "&G"
    data = _saved(workbook)
    vml = (
        '<xml xmlns:v="urn:schemas-microsoft-com:vml" xmlns:o="urn:schemas-microsoft-com:office:office">'
        '<v:shape id="LH" o:spid="_x0000_s1025" type="#_x0000_t75" style="width:90pt;height:30pt">'
        f'<v:imagedata {source} o:title="logo"/><o:lock v:ext="edit" rotation="t"/></v:shape></xml>'
    ).encode()
    image_rels = (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rId1" Type="{OFFICE}/image" Target="../media/image1.png"/></Relationships>'
    ).encode()
    sheet_rels = (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rId7" Type="{OFFICE}/vmlDrawing" Target="../drawings/vmlDrawing1.vml"/>'
        "</Relationships>"
    ).encode()
    sheet = _part(data, "xl/worksheets/sheet1.xml").replace(
        b"</worksheet>", f'<legacyDrawingHF xmlns:r="{OFFICE}" r:id="rId7"/></worksheet>'.encode()
    )
    types = _part(data, "[Content_Types].xml").replace(
        b"<Default ",
        b'<Default Extension="png" ContentType="image/png"/>'
        b'<Default Extension="vml" ContentType="application/vnd.openxmlformats-officedocument.vmlDrawing"/>'
        b"<Default ",
        1,
    )
    return _with_parts(
        data,
        {
            "xl/worksheets/sheet1.xml": sheet,
            "xl/worksheets/_rels/sheet1.xml.rels": sheet_rels,
            "xl/drawings/vmlDrawing1.vml": vml,
            "xl/drawings/_rels/vmlDrawing1.vml.rels": image_rels,
            "xl/media/image1.png": LOGO,
            "[Content_Types].xml": types,
        },
    )


def _opened(data: bytes) -> Any:
    return load_workbook(io.BytesIO(data))


def test_a_workbook_takes_the_templates_header_and_body_and_none_of_its_sheets() -> None:
    data = render(TABLES, ".xlsx", "Book", ACCENT, _book())
    workbook = _opened(data)
    assert workbook.sheetnames == ["Figures", "More"], "the export's sheets, in place of the template's"
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        assert not any(b"STALE" in package.read(name) for name in package.namelist())
        assert b"Northwind Theme" in package.read("xl/theme/theme1.xml"), "the template's theme"
    assert "Northwind Note" in workbook.named_styles and not workbook.defined_names
    assert workbook.active.title == "Figures"
    for sheet in workbook.worksheets:
        header = sheet["A1"]
        assert (header.font.name, header.font.b, header.font.color.rgb) == ("Arial", True, "00FFFFFF")
        assert header.fill.fgColor.rgb == "00112233", "the template's fill, not the accent"
        assert (header.border.bottom.style, header.alignment.horizontal) == ("medium", "center")
        body = sheet["A2"]
        assert (body.font.name, body.font.sz, body.font.i) == ("Georgia", 9, True)
        assert body.fill.fill_type is None and body.border.bottom.style == "thin"
        assert (body.alignment.vertical, body.alignment.indent) == ("top", 1)
        assert sheet.freeze_panes == "A2" and sheet.auto_filter.ref == sheet.dimensions
    figures = workbook["Figures"]
    assert figures["B2"].alignment.wrap_text, "a long text wraps, as in the plain export"
    assert (figures["A3"].value, figures["B3"].value, figures["B3"].data_type) == ("007", "=1+1", "s")
    assert figures.column_dimensions["A"].width == 7, "the export's widths, not the template's"


def test_every_sheet_takes_the_templates_page_and_its_header_and_footer() -> None:
    for sheet in _opened(render(TABLES, ".xlsx", "Book", ACCENT, _book())).worksheets:
        assert (sheet.page_setup.orientation, sheet.page_setup.paperSize) == ("landscape", 9)
        assert sheet.page_setup.fitToWidth == 1 and sheet.sheet_properties.pageSetUpPr.fitToPage
        assert (sheet.page_margins.left, sheet.page_margins.top) == (1.5, 1.25)
        assert sheet.print_options.gridLines
        assert sheet.oddHeader.center.text == "Confidential"
        assert sheet.oddFooter.right.text == "Page &P of &N"


def test_the_headers_picture_is_on_every_sheet() -> None:
    data = render(TABLES, ".xlsx", "Book", ACCENT, _with_logo(_book()))
    from lxml import etree

    with zipfile.ZipFile(io.BytesIO(data)) as package:
        names = package.namelist()
        types = package.read("[Content_Types].xml")
        assert b'Extension="vml"' in types and b'Extension="png"' in types
        drawings = set()
        for n in (1, 2):
            sheet = etree.fromstring(package.read(f"xl/worksheets/sheet{n}.xml"))
            (hf,) = sheet.findall(f"{{{MAIN}}}legacyDrawingHF")
            assert etree.QName(sheet[sheet.index(hf) - 1]).localname == "headerFooter" and hf is sheet[-1]
            rels = etree.fromstring(package.read(f"xl/worksheets/_rels/sheet{n}.xml.rels"))
            (link,) = [r for r in rels if r.get("Id") == hf.get(f"{{{OFFICE}}}id")]
            drawing = "xl/drawings/" + link.get("Target").rsplit("/", 1)[-1]
            drawings.add(drawing)
            assert b'o:relid="rId1"' in package.read(drawing)
            (image,) = etree.fromstring(
                package.read(drawing.replace("drawings/", "drawings/_rels/") + ".rels")
            )
            assert package.read("xl/media/" + image.get("Target").rsplit("/", 1)[-1]) == LOGO
        assert len(drawings) == 2, "one drawing per sheet"
        assert sum(name.startswith("xl/media/") for name in names) == 1, "the picture once"
    workbook = _opened(data)
    assert [sheet.oddHeader.left.text for sheet in workbook.worksheets] == ["&G", "&G"]


def test_a_template_without_a_body_cell_lends_its_header_without_the_fill() -> None:
    sheet = _opened(render(TABLES, ".xlsx", "Book", ACCENT, _book(body=False))).worksheets[0]
    body = sheet["A2"]
    assert (body.font.name, body.font.b, body.border.bottom.style) == ("Arial", True, "medium")
    assert body.fill.fill_type is None


def test_a_template_with_no_styled_cell_gives_a_bold_header_and_no_accent() -> None:
    sheet = _opened(render(TABLES, ".xlsx", "Book", ACCENT, _book(header=False, body=False))).worksheets[0]
    assert sheet["A1"].font.b and sheet["A1"].fill.fill_type is None
    assert not sheet["A2"].font.b and sheet["A2"].alignment.vertical == "top"
    assert sheet.page_setup.orientation == "landscape", "the print settings still go"


def test_a_row_styled_whole_lends_its_style() -> None:
    workbook = Workbook()
    workbook.active.row_dimensions[1].font = Font(name="Verdana", bold=True)
    workbook.active.row_dimensions[1].fill = PatternFill("solid", fgColor="AABBCC")
    header = _opened(render(TABLES, ".xlsx", "Book", ACCENT, _saved(workbook))).worksheets[0]["A1"]
    assert (header.font.name, header.fill.fgColor.rgb) == ("Verdana", "00AABBCC")


def test_without_a_template_the_workbook_is_the_plain_one_to_the_byte() -> None:
    data = render(TABLES, ".xlsx", "Book", ACCENT)
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        kept = sorted(name for name in package.namelist() if not name.startswith("docProps/"))
        digest = hashlib.sha256(b"".join(package.read(name) for name in kept)).hexdigest()
    assert digest == PLAIN_DIGEST, "the plain layout changed: raise RENDERER_VERSION, then this digest"
    sheet = _opened(data).worksheets[0]
    assert sheet["A1"].fill.fgColor.rgb == f"00{ACCENT}" and sheet["A1"].font.b
    assert sheet.page_setup.orientation is None and not sheet.oddHeader.center.text


def _macro_enabled(data: bytes) -> bytes:
    types = _part(data, "[Content_Types].xml").replace(
        b"spreadsheetml.sheet.main+xml", b"application/vnd.ms-excel.sheet.macroEnabled.main+xml"
    )
    return _with_parts(data, {"[Content_Types].xml": types})


def _external_link(data: bytes) -> bytes:
    link = (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rId1" Type="{OFFICE}/externalLinkPath" Target="file:///c:/Budget.xlsx" '
        'TargetMode="External"/></Relationships>'
    )
    return _with_parts(
        data,
        {
            "xl/externalLinks/externalLink1.xml": b"<externalLink/>",
            "xl/externalLinks/_rels/externalLink1.xml.rels": link.encode(),
        },
    )


def _external_relationship(data: bytes) -> bytes:
    link = (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rId9" Type="{OFFICE}/image" Target="https://elsewhere.test/logo.png" '
        'TargetMode="External"/></Relationships>'
    )
    return _with_parts(data, {"xl/worksheets/_rels/sheet2.xml.rels": link.encode()})


def _as_template(data: bytes) -> bytes:
    types = _part(data, "[Content_Types].xml").replace(
        b"spreadsheetml.sheet.main", b"spreadsheetml.template.main"
    )
    return _with_parts(data, {"[Content_Types].xml": types})


@pytest.mark.parametrize(
    ("data", "said"),
    [
        (lambda: _with_parts(_book(), {"xl/vbaProject.bin": b"x"}), "holds a macro"),
        (lambda: _macro_enabled(_book()), "holds a macro"),
        (lambda: _with_parts(_book(), {"xl/embeddings/oleObject1.bin": b"x"}), "embedded object"),
        (lambda: _external_link(_book()), "links to another workbook"),
        (lambda: _external_relationship(_book()), "links to something outside the file (`image`)"),
        (lambda: _with_logo(_book(), source='src="https://elsewhere.test/logo.png"'), "(`picture`)"),
        (lambda: _with_logo(_book(), source='src="\\\\share\\logo.png"'), "(`picture`)"),
        (lambda: _as_template(_book()), "save it as a `.xlsx` file"),
        (lambda: b"x" * (10 * 1024 * 1024 + 1), "at most 10 MiB"),
        (lambda: b"prose", "not an Excel workbook"),
    ],
    ids=[
        "macro",
        "xlsm",
        "object",
        "external-link",
        "remote",
        "remote-picture",
        "share",
        "xltx",
        "size",
        "prose",
    ],
)
def test_a_workbook_that_would_run_or_fetch_something_is_refused(data: Any, said: str) -> None:
    with pytest.raises(DocumentError, match="template") as refused:
        check(data(), ".xlsx")
    assert said in str(refused.value)


def test_a_plain_workbook_and_one_with_a_logo_pass_the_check() -> None:
    check(_book(), ".xlsx")
    check(_with_logo(_book()), ".xlsx")


async def test_a_workbook_template_is_checked_and_written_in_a_child_process() -> None:
    template = _with_logo(_book())
    await check_in_child(template, ".xlsx", timeout_s=60)
    with pytest.raises(DocumentError, match="holds a macro"):
        await check_in_child(_macro_enabled(_book()), ".xlsx", timeout_s=60)
    data = await render_in_child(TABLES, ".xlsx", title="T", accent=ACCENT, timeout_s=60, template=template)
    sheet = _opened(data).worksheets[0]
    assert sheet.oddHeader.center.text == "Confidential" and sheet["A1"].font.name == "Arial"


def test_the_announced_formats_are_those_the_core_dresses() -> None:
    from tranibor_api.extensions import EXPORT_TEMPLATE_FORMATS

    assert frozenset({"docx", "pptx", "xlsx"}) == EXPORT_TEMPLATE_FORMATS
    assert {extension.lstrip(".") for extension in TEMPLATED} == EXPORT_TEMPLATE_FORMATS

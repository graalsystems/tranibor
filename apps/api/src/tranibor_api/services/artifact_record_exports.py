# SPDX-License-Identifier: Apache-2.0
"""A collection's records as a file the reader downloads (S97-09g, ADR 0314 §8 and §9, ADR 0293): CSV or xlsx.

**From the records, never from the page.** A page cannot download (ADR 0301 §5); the console offers the export
instead, built here from the rows `artifact_records.every_record` hands over: the same door and the same
records the caller lists, the shared ones and their own private ones, nobody else's.

**Values only.** A cell is a value, never a formula, as in `documents/xlsx.py`: a reader typed the records,
and a spreadsheet runs what a page only shows. In the workbook a text is a text cell (a text that starts with
`=`, `+`, `-` or `@` carries the quote prefix), a number a number, a boolean a boolean, a date a date. A CSV
has no types: a text that a spreadsheet would read as a formula (`=`, `+`, `-`, `@`, a tab or a carriage
return first) is written after a `'`, which spreadsheets show as text; numbers and booleans are written as
they are, so `-3` stays a number.

**No reader's identity.** The columns are the record's id (`record id`, a name no property can take) and the
properties the collection declares, in its order, then any other property a record still holds (a record
written under an earlier schema is never dropped, ADR 0314 §1). Who wrote a record (`updated_by`), whose
private record it is, when and at which version are not columns: an export carries a person only where the
collection holds one as data.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import date
from typing import Any, Final, Literal
from urllib.parse import quote

from openpyxl import Workbook
from openpyxl.styles import Font
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.storage import ObjectStore
from tranibor_core.artifact_records import Collection

from ..rbac import Principal
from . import artifact_records

ExportFormat = Literal["csv", "xlsx"]
FORMATS: Final[tuple[ExportFormat, ...]] = ("csv", "xlsx")
MEDIA_TYPES: Final[dict[ExportFormat, str]] = {
    "csv": "text/csv; charset=utf-8",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
#: What a spreadsheet reads as the start of a formula in a cell it is given as text.
FORMULA_STARTS: Final = ("=", "+", "-", "@", "\t", "\r")
#: The first column's header: a property's name has no space (`tranibor_core.artifact_records.PROPERTY_NAME`).
ID_COLUMN: Final = "record id"
#: A record as it is exported: its id, and its properties.
Row = tuple[str, dict[str, Any]]


@dataclass(frozen=True, slots=True)
class Export:
    """The file: its bytes, its media type and the headers it is served with."""

    data: bytes
    media_type: str
    headers: dict[str, str]


def columns_of(declared: Collection | None, rows: list[Row]) -> list[str]:
    """The properties: the declared ones in their order, then any other a record holds, sorted."""
    named = [field.name for field in declared.fields] if declared is not None else []
    others = sorted({key for _, data in rows for key in data} - set(named))
    return [*named, *others]


def _csv_cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return repr(value)
    text = str(value)
    return f"'{text}" if text.startswith(FORMULA_STARTS) else text


def to_csv(columns: list[str], rows: list[Row]) -> bytes:
    """RFC 4180, comma-separated, UTF-8 with a byte order mark so that a spreadsheet keeps the accents."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow([ID_COLUMN, *columns])
    for record_id, data in rows:
        writer.writerow([_csv_cell(record_id), *(_csv_cell(data.get(name)) for name in columns)])
    return ("﻿" + buffer.getvalue()).encode("utf-8")


def _is_date(declared: Collection | None, name: str) -> bool:
    field = declared.field(name) if declared is not None else None
    return field is not None and field.kind == "date"


def _xlsx_cell(cell: Any, value: Any, *, a_date: bool) -> None:
    if value is None:
        return
    if a_date and isinstance(value, str):
        try:
            cell.value = date.fromisoformat(value)
        except ValueError:
            pass
        else:
            cell.number_format = "yyyy-mm-dd"
            return
    if isinstance(value, bool | int | float):
        cell.value = value
        return
    cell.value = str(value)
    cell.data_type = "s"  # never the formula openpyxl makes of a text that starts with `=`
    if cell.value[:1] in "=+-@":
        cell.quotePrefix = True


def to_xlsx(
    columns: list[str], rows: list[Row], *, declared: Collection | None, sheet: str, title: str
) -> bytes:
    """One sheet named after the collection: a bold header row, then one row per record."""
    workbook = Workbook()
    worksheet = workbook.active
    assert worksheet is not None
    worksheet.title = sheet[:31]
    workbook.properties.title = title
    workbook.properties.creator = ""
    for c, name in enumerate([ID_COLUMN, *columns], start=1):
        header = worksheet.cell(row=1, column=c)
        _xlsx_cell(header, name, a_date=False)
        header.font = Font(bold=True)
    for r, (record_id, data) in enumerate(rows, start=2):
        _xlsx_cell(worksheet.cell(row=r, column=1), record_id, a_date=False)
        for c, name in enumerate(columns, start=2):
            _xlsx_cell(worksheet.cell(row=r, column=c), data.get(name), a_date=_is_date(declared, name))
    worksheet.freeze_panes = "A2"
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


async def export(
    session: AsyncSession,
    store: ObjectStore,
    principal: Principal,
    artifact_id: str,
    collection: str,
    format_: ExportFormat,
) -> Export:
    """The collection's records the caller reads, as a `format_` file named after the artifact and the
    collection; the refusals of `artifact_records` otherwise (404 for an artifact the caller does not read and
    for a collection its manifest does not declare, unless the caller is the owner)."""
    title, declared, kept = await artifact_records.every_record(
        session, store, principal, artifact_id, collection
    )
    rows: list[Row] = [(row.record_id, dict(row.data)) for row in kept]
    columns = columns_of(declared, rows)
    if format_ == "xlsx":
        data = to_xlsx(columns, rows, declared=declared, sheet=collection, title=title)
    else:
        data = to_csv(columns, rows)
    filename = f"{title} - {collection}.{format_}"
    return Export(
        data=data,
        media_type=MEDIA_TYPES[format_],
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename, safe='')}",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox; default-src 'none'",
            "Cache-Control": "no-store",
        },
    )

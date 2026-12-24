# SPDX-License-Identifier: Apache-2.0
"""A CSV or TSV file as a markdown table an agent can read as figures.

The file is data: a cell that starts like a formula is text, here as everywhere (ADR 0293 §3, the
platform's exports write values only). What is kept is bounded in rows, columns and cell length, and each
bound that cut something is said in a warning, so the person can be told what was not read.

A spreadsheet's export is UTF-8, UTF-16 with its mark, or a western Windows code page; the separator is
the comma, the semicolon, the tab or the pipe, read from the first lines.
"""

from __future__ import annotations

import csv
import io

from .xlsx import cell_text

MAX_COLUMNS = 100
MAX_CELL_CHARS = 2000
SNIFF_CHARS = 16_384
SEPARATORS = ",;\t|"


def decoded(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", "replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", "replace")


def _separator(text: str, extension: str) -> str:
    if extension == ".tsv":
        return "\t"
    first = text[:SNIFF_CHARS].splitlines()[:20]
    header = first[0] if first else ""
    # The separator the header line holds most of, quoted parts aside: a comma inside a figure of a
    # semicolon file (`1,5`) does not win.
    outside = "".join(header.split('"')[::2])
    return max(SEPARATORS, key=outside.count) if any(s in outside for s in SEPARATORS) else ","


def table_to_markdown(data: bytes, extension: str, rows_kept: int) -> tuple[str, list[str]]:
    """The markdown of the file (its first `rows_kept` data rows under its header) and one sentence per
    bound that left something out. Raises `csv.Error` for a file the reader cannot follow."""
    text = decoded(data)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=_separator(text, extension))
    shown: list[list[str]] = []
    total, widest, long_cells = 0, 0, 0
    for row in reader:
        if not any(cell.strip() for cell in row):
            continue
        total += 1
        widest = max(widest, len(row))
        if len(shown) <= rows_kept:  # the header and `rows_kept` rows
            long_cells += sum(len(cell) > MAX_CELL_CHARS for cell in row[:MAX_COLUMNS])
            shown.append([cell_text(cell[:MAX_CELL_CHARS]) for cell in row[:MAX_COLUMNS]])
    if not shown:
        return "", []
    width = min(widest, MAX_COLUMNS)
    lines = [f"## Table: {total - 1} rows, {widest} columns", ""]
    for index, row in enumerate(shown):
        lines.append("| " + " | ".join(row + [""] * (width - len(row))) + " |")
        if index == 0:
            lines.append("|" + " --- |" * width)
    warnings: list[str] = []
    if total - 1 > rows_kept:
        warnings.append(f"{total - 1 - rows_kept} more rows not read (the first {rows_kept} are kept)")
    if widest > MAX_COLUMNS:
        warnings.append(f"{widest - MAX_COLUMNS} more columns not read (the first {MAX_COLUMNS} are kept)")
    if long_cells:
        warnings.append(f"{long_cells} cells cut at {MAX_CELL_CHARS} characters")
    return "\n".join([*lines, "", *warnings]) + "\n", warnings

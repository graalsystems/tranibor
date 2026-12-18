# SPDX-License-Identifier: Apache-2.0
"""A report exported to an Office file (S97-07, ADR 0309 §2 and §4).

In a child process: `python -m tranibor_api.documents.report .ext`. A report is data the platform draws; its
exports draw the same `ResolvedReport` the page draws, so a figure is the same in every format.
`export_report` checks and resolves the report (`tranibor_core.report.resolve_report`), then writes:

- `pptx` (`report_pptx`): a slide per section, a section being a heading of level 1 or 2 and the blocks up to
  the next one; a section that does not fit goes on with the next slide. Figures are a row of boxes, charts
  are native PowerPoint charts holding the resolved values, tables are native tables with their total row.
- `docx` (`report_docx`): headings, text, figures as a small table, a chart as the table of its values (no
  native Word chart), tables with their total row, callouts as a shaded box.
- `xlsx` (`report_xlsx`): a first sheet of the stated parameters and every figure, then one sheet per dataset,
  typed cells and the unit in each header. Values only, never a formula (ADR 0293 §3).

A report that does not check is refused with `DocumentError`, its sentences those of `ReportRefusedError`, and
no file is written. In the child process, as `documents.render`: a JSON object
`{"report", "accent", "template", "files"}` on stdin (`template` base64 or null, `files` the rows of each
dataset kept in a file of the run, read by the caller, or null), the bytes on stdout, a refusal on stderr.
"""

from __future__ import annotations

import base64
import json
import sys
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from tranibor_contracts.report import Report
from tranibor_core.report import LoadRows, ReportRefusedError, ResolvedReport, resolve_report

from .errors import DocumentError

#: The formats a report is exported to.
REPORT_FORMATS = ("pptx", "docx", "xlsx")
#: Those an organisation's template dresses.
REPORT_TEMPLATED = ("pptx", "docx")


def resolved(document: Report | Mapping[str, Any], *, load_rows: LoadRows | None = None) -> ResolvedReport:
    """The report checked and every figure computed; `DocumentError` with the check's sentences otherwise."""
    try:
        return resolve_report(document, load_rows=load_rows)
    except ReportRefusedError as refusal:
        raise DocumentError(str(refusal)) from refusal


def export_report(
    document: Report | Mapping[str, Any] | ResolvedReport,
    format_: str,
    *,
    accent: str,
    template: bytes | None = None,
    load_rows: LoadRows | None = None,
) -> bytes:
    """The report as a file of `format_` (`pptx`, `docx` or `xlsx`). `template`, an organisation's `.pptx` or
    `.docx` (`documents.template`), dresses a deck or a document as it dresses a Markdown export; a workbook
    has no design to take. Raises `DocumentError` with a sentence, and writes nothing, for a report that does
    not check, a format it is not exported to, or a deck of too many slides."""
    format_ = format_.lstrip(".")
    if format_ not in REPORT_FORMATS:
        raise DocumentError(f"`{format_}` is not a format a report is exported to: one of pptx, docx or xlsx")
    report = document if isinstance(document, ResolvedReport) else resolved(document, load_rows=load_rows)
    write: Callable[..., bytes]
    if format_ == "pptx":
        from .report_pptx import write
    elif format_ == "docx":
        from .report_docx import write
    else:
        from .report_xlsx import write

        return write(report, accent)
    return write(report, accent, template)


def _loader(files: Mapping[str, Sequence[Sequence[Any]]] | None) -> LoadRows | None:
    if files is None:
        return None
    given = dict(files)

    def load(name: str, path: str) -> Sequence[Sequence[Any]]:
        if name not in given:
            raise ReportRefusedError([f"The rows of the dataset `{name}` (`{path}`) were not read."])
        return given[name]

    return load


async def export_report_in_child(
    document: Report | Mapping[str, Any],
    format_: str,
    *,
    accent: str,
    timeout_s: float,
    template: bytes | None = None,
    files: Mapping[str, Sequence[Sequence[Any]]] | None = None,
) -> bytes:
    """`export_report` in a child process, started as `documents.render` is
    (`knowledge.conversion.run_child`): a bare environment, a timeout, a low priority. `files` are the rows of
    the datasets kept in a file of the run, read by the caller. Raises `DocumentError` with a sentence on any
    failure, a refusal included."""
    from ..knowledge.conversion import ConversionError, run_child

    body = document.model_dump(mode="json", exclude_none=True) if isinstance(document, Report) else document
    dress = base64.b64encode(template).decode("ascii") if template is not None else None
    asked = {"report": body, "accent": accent, "template": dress, "files": files}
    try:
        return await run_child(
            "tranibor_api.documents.report",
            [format_],
            json.dumps(asked).encode("utf-8"),
            timeout_s=timeout_s,
            what="exporting the report",
        )
    except ConversionError as failure:
        raise DocumentError(str(failure)) from failure


def main(argv: list[str]) -> int:
    try:
        asked = json.loads(sys.stdin.buffer.read())
        dress = asked.get("template")
        template = base64.b64decode(dress) if dress is not None else None
        data = export_report(
            asked["report"],
            argv[1],
            accent=asked["accent"],
            template=template,
            load_rows=_loader(asked.get("files")),
        )
    except DocumentError as refusal:
        sys.stderr.write(str(refusal))
        return 1
    except Exception as failure:  # a traceback is nothing to show a person, nor a model
        sys.stderr.write(f"the report could not be exported ({type(failure).__name__})")
        return 1
    sys.stdout.buffer.write(data)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

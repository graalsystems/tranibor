# SPDX-License-Identifier: Apache-2.0
"""A report: data the platform draws (ADR 0309 §2, S97-05).

- `check_report(document)`: the report, checked beyond its schema; `ReportRefusedError` says which dataset,
  column, measure or parameter is wrong and where.
- `resolve_report(document, load_rows=...)`: every figure of the report, computed from its datasets; what the
  page (S97-06) and the exports (S97-07) draw.
"""

from __future__ import annotations

from .check import ReportRefusedError, check_report
from .expression import ExpressionError, parse
from .resolve import (
    LoadRows,
    ResolvedBlock,
    ResolvedChart,
    ResolvedColumn,
    ResolvedColumns,
    ResolvedDataset,
    ResolvedEntry,
    ResolvedFigure,
    ResolvedFigures,
    ResolvedReport,
    ResolvedSeries,
    ResolvedTable,
    ResolvedText,
    ResolvedTimeline,
    aggregate,
    measure_value,
    resolve_report,
)

__all__ = [
    "ExpressionError",
    "LoadRows",
    "ReportRefusedError",
    "ResolvedBlock",
    "ResolvedChart",
    "ResolvedColumn",
    "ResolvedColumns",
    "ResolvedDataset",
    "ResolvedEntry",
    "ResolvedFigure",
    "ResolvedFigures",
    "ResolvedReport",
    "ResolvedSeries",
    "ResolvedTable",
    "ResolvedText",
    "ResolvedTimeline",
    "aggregate",
    "check_report",
    "measure_value",
    "parse",
    "resolve_report",
]

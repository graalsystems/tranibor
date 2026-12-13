# SPDX-License-Identifier: Apache-2.0
"""A document written from Markdown (ADR 0293): the knowledge converter, the other way round.

`knowledge.convert` turns a PPTX, DOCX or XLSX into Markdown, in a child process. This package turns Markdown
into one of them, in a child process started the same way (`knowledge.conversion.run_child`).
"""

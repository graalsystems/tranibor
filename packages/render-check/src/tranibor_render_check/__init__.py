# SPDX-License-Identifier: Apache-2.0
"""The render check (ADR 0309 §6, S97-04): a revision is opened before it is delivered, in a sandbox.

A page is opened by a headless Chromium, in light and dark mode, at a desktop and a phone width, with no
network; an Office export is drawn by LibreOffice, then Poppler. What it showed is one JSON document,
`findings.json`, whose shape is the contract's `render-check.schema.json`. This program runs only in its job
image: the API and the workers never import it.
"""

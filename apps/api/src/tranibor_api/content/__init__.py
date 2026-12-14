# SPDX-License-Identifier: Apache-2.0
"""The content host (ADR 0301): the origin of its own a page written by a model is served from.

- `origin.py`: what `TRANIBOR_CONTENT_ORIGIN` may be, and the names it may not share;
- `headers.py`: the policies of the shell, of the page and of a refusal, as pure functions;
- `libraries.py`: the closed list of scripts `/libs/` serves, read from `libs/manifest.json`;
- `host.py`: the small application that answers under that host, before anything of the API.

This module imports nothing: `config.py` reads `origin.py` through it.
"""

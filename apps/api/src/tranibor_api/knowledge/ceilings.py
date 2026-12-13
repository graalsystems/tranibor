# SPDX-License-Identifier: Apache-2.0
"""What a refusal for size says (S93-04): the limit, the setting that raises it, and the way out.

A built-in knowledge base is meant for a small corpus. Every place that refuses a document or a page for
size words its refusal here, so that the three parts are never left out: what the limit is, which setting
raises it, and that beyond it the corpus belongs in an external index (`index_backend: external`, ADR 0291).
"""

from __future__ import annotations

#: The way out, worded once.
BEYOND = "beyond it, keep the corpus in an external index (`index_backend: external`, ADR 0291)"


def too_many_documents(slug: str | None, held: int, limit: int) -> str:
    """The base holds `limit` documents already (`slug` is `None` where the base is named elsewhere)."""
    subject = f"knowledge base `{slug}` already holds" if slug else "the knowledge base already holds"
    return (
        f"{subject} {held} documents, the {limit} its deployment allows "
        f"(`TRANIBOR_KNOWLEDGE_MAX_DOCUMENTS`, the platform's `knowledge_max_documents`): raise the "
        f"setting, or {BEYOND}"
    )


def too_large(mib: int, *, what: str = "a document") -> str:
    return (
        f"{what} is at most {mib} MiB (`TRANIBOR_KNOWLEDGE_MAX_UPLOAD_MIB`, the platform's "
        f"`knowledge_max_upload_mib`): raise the setting, split the file, or {BEYOND}"
    )

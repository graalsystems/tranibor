# SPDX-License-Identifier: Apache-2.0
"""`tools/gen_contracts.py` keeps a description inside its comment: a glob's `*/` would end it (#3281)."""

from __future__ import annotations

from tools.gen_contracts import Emitter


def test_a_glob_in_a_description_does_not_close_the_comment() -> None:
    schema = {
        "type": "object",
        "properties": {
            "diff_exclude": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Absent: the lock files (`**/*.lock`, `**/uv.lock`).",
            }
        },
    }
    typed = Emitter(schema).type_of(schema, 0)
    comment = next(line for line in typed.splitlines() if "/**" in line)
    assert comment.count("*/") == 1 and comment.rstrip().endswith("*/")
    assert "**\\/*.lock" in comment

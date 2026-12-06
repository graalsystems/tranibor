# SPDX-License-Identifier: Apache-2.0
"""What the contract says of an image given to a discussion is what the API does (S63-93b, ADR 0237).

Contract only: the descriptions of `uploadMyConversationFiles`, `ConversationFile.filename` and
`Problem.code`. The figures are read from `services.discussion_images`, so that a limit moved in the code
without the contract (or the reverse) turns this red: an external client reads the contract, not the code.
"""

from __future__ import annotations

import pathlib
from typing import Any

import yaml
from tranibor_api.services import discussion_images

ROOT = pathlib.Path(__file__).resolve().parents[2]
SPEC: dict[str, Any] = yaml.safe_load((ROOT / "packages" / "contracts" / "openapi.yaml").read_text())
SCHEMAS = SPEC["components"]["schemas"]


def _flat(text: object) -> str:
    return " ".join(str(text).split())


def _described(operation_id: str) -> str:
    for item in SPEC["paths"].values():
        for operation in item.values():
            if isinstance(operation, dict) and operation.get("operationId") == operation_id:
                return _flat(operation.get("description", ""))
    raise AssertionError(operation_id)


def test_the_upload_states_the_limits_and_the_formats_an_image_is_kept_in() -> None:
    said = _described("uploadMyConversationFiles")
    assert f"at most {discussion_images.MAX_EDGE} pixels a side" in said
    assert "2048" not in said, "the edge before S63-93b"
    assert f"more than {discussion_images.MAX_PIXELS // 1_000_000} million pixels" in said
    assert f"a WebP of more than {discussion_images.MAX_WEBP_PIXELS // 1_000_000} million pixels" in said
    assert f"JPEG quality {discussion_images.JPEG_QUALITY}" in said
    assert f"at most {discussion_images.MAX_KEPT_BYTES / 1_000_000:g} MB" in said
    # A transparent image, and an opaque PNG (a screenshot) that fits, stay PNG.
    assert "a transparent image as PNG" in said and "an opaque PNG as PNG when it fits" in said


def test_the_upload_says_the_stored_name_names_the_kept_format() -> None:
    """`filename` keeps its schema and changes its meaning for an image: a client that matches the answer by
    the name it sent must be told."""
    said = _described("uploadMyConversationFiles")
    for extension in set(discussion_images.KEPT_EXTENSIONS.values()):
        assert f"`{extension}`" in said, extension
    assert discussion_images.kept_name("sticker.webp", "image/jpeg") == "sticker.jpg"
    assert "`sticker.webp` kept as a JPEG is listed as `sticker.jpg`" in said
    assert discussion_images.kept_name("really-a-png.jpg", "image/png") == "really-a-png.png"
    assert "`really-a-png.jpg` holding a PNG as `really-a-png.png`" in said
    named = _flat(SCHEMAS["ConversationFile"]["properties"]["filename"].get("description", ""))
    assert "extension of the format it was kept in" in named


def test_every_image_refusal_code_is_in_the_contract() -> None:
    said = _described("uploadMyConversationFiles")
    code = _flat(SCHEMAS["Problem"]["properties"]["code"]["description"])
    for refusal in discussion_images.IMAGE_REFUSALS:
        assert f"`{refusal}`" in said, refusal
        assert f"`{refusal}`" in code, refusal
    assert "uploadMyConversationFiles" in code


def test_the_refusal_of_a_model_that_does_not_read_images_names_its_code() -> None:
    no_vision = discussion_images.refused_without_vision("some-model").extra["code"]
    code = _flat(SCHEMAS["Problem"]["properties"]["code"]["description"])
    assert f"`{no_vision}`" in code
    files = _flat(SCHEMAS["ConversationMessageCreate"]["properties"]["files"]["description"])
    assert f"code `{no_vision}`" in files


def test_the_upload_answers_one_file_per_file_sent_to_match_by_position() -> None:
    """The API answers the files of this upload in the order sent, not the discussion's files
    (`apps/api/tests/test_discussion_files.py::test_an_upload_answers_its_own_files_in_the_order_sent`): since
    an image's name may change, position is what a client matches by."""
    for item in SPEC["paths"].values():
        operation = item.get("post")
        if isinstance(operation, dict) and operation.get("operationId") == "uploadMyConversationFiles":
            said = _flat(operation["responses"]["201"]["description"])
            break
    else:
        raise AssertionError("uploadMyConversationFiles")
    assert "one per file sent and in the order sent" in said
    assert "by position, not by `filename`" in said

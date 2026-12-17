"""What the platform masks itself in a turn whose calls cross no gateway (ADR 0307)."""

from __future__ import annotations

import pytest
from tranibor_core.text_guard import TextGuard

KEY = "AKIA" + "IOSFODNN7EXAMPLE"  # gitleaks:allow
MAIL = "jane.roe@example.org"


def test_a_guard_masks_what_its_policy_masks_and_nothing_else() -> None:
    said = f"the key is {KEY}, write to {MAIL}"
    assert TextGuard().text(said) == said
    secrets = TextGuard(secrets=True).text(said)
    assert KEY not in secrets and MAIL in secrets
    personal = TextGuard(pii=("email",)).text(said)
    assert KEY in personal and MAIL not in personal
    both = TextGuard(secrets=True, pii=("email",)).text(said)
    assert KEY not in both and MAIL not in both


def test_every_string_of_a_document_is_masked_and_its_shape_is_kept() -> None:
    document = {"rows": [{"owner": MAIL, "n": 3}, [MAIL, None, True]], "note": "nothing"}
    masked = TextGuard(pii=("email",)).document(document)
    assert MAIL not in str(masked)
    assert masked["rows"][0]["n"] == 3 and masked["rows"][1][1:] == [None, True]
    assert (list(masked), masked["note"]) == (["rows", "note"], "nothing")


def test_a_guard_is_read_back_as_it_was_stored() -> None:
    for guard in (TextGuard(), TextGuard(True), TextGuard(False, ("email", "phone"))):
        assert TextGuard.read(guard.stored()) == guard


@pytest.mark.parametrize("lost", [None, "mask", [], {}, {"pii": ["email"]}])
def test_a_lost_setting_masks_secrets(lost: object) -> None:
    assert TextGuard.read(lost).secrets is True

"""S63-47: every conversation error code has a plain-language message, in English and French.

The API names why a turn did not go through with a stable `code`: the `code` of a problem (409s of the
conversation routes and services), the `error.code` of a failed answer (`AgentResponseError`), and the code
the stream's `error` event carries. The console shows a person-sized message for each (`ask.error.<code>` in
`apps/web/src/lib/i18n/{en,fr}.ts`, mapped by `apps/web/src/lib/ask-errors.ts`). This test reads the API's
sources for those codes and fails when one has no message in a language, or the console's table lists one
the API never says (a stale entry), apart from the two only the client can tell.
"""

from __future__ import annotations

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
API = ROOT / "apps" / "api" / "src" / "tranibor_api"
I18N = ROOT / "apps" / "web" / "src" / "lib" / "i18n"
ASK_ERRORS = ROOT / "apps" / "web" / "src" / "lib" / "ask-errors.ts"

#: Where a conversation's refusals and failures are raised (the conversation routes and services, the turn
#: loop, the stream).
CONVERSATION_SOURCES = (
    *sorted((API / "services").glob("conversation*.py")),
    API / "services" / "conversations.py",
    API / "services" / "my_conversations.py",
    API / "services" / "turn_follow.py",
    API / "services" / "turn_cancels.py",
    API / "services" / "agent_sessions.py",
    API / "services" / "assistant_resolution.py",
    API / "routers" / "conversations.py",
    API / "routers" / "assistant_conversations.py",
    API / "schemas" / "agent_sessions.py",
)

#: Codes of a conversation that name a refusal of one action on an item, a proposal or a file (not why a turn
#: stopped): they are shown where the action is, with the server's own sentence (S63-64, S63-65).
ACTION_CODES = {
    "item_state_changed",
    "no_form",
    "item_forbidden",
    "item_not_found",
    "interpreter_not_running",
    "title_invalid",
    "not_available",
    "launch_rebound",
    "launch_forbidden",
    "restricted_token",
    "account_not_connected",
}

#: Why a turn placed on the person's own runner did not go through (S89-41): named by the runner-turn service
#: and the runner's result, as constants and not as the strings the scan above reads. `runner_unsupported` is
#: the console's message ahead of the platform saying it (nothing raises it yet).
RUNNER_CODES = {
    "runner_offline",
    "runner_lost",
    "runner_exited",
    "runner_not_offered",
    "runner_unsupported",
    "subscription_limited",
    "subscription_unauthorized",
    # Ways a runner-placed turn ends that are not about the runner's state: the platform's own timeout, the
    # runner's `not_ready` status, a failed or empty answer, a turn that lost its lease.
    "timeout",
    "not_ready",
    "agent_error",
    "lease_lost",
}

#: Codes `runner_turns.py` raises that never reach the person's thread (a runner's post refused).
RUNNER_NOT_SHOWN = {"delta_out_of_order"}

#: Codes only the console can tell (it never receives them from the API).
CLIENT_ONLY = {"network_lost", "tool_failed"}


def _api_codes() -> set[str]:
    codes: set[str] = set()
    for path in CONVERSATION_SOURCES:
        text = path.read_text(encoding="utf-8")
        codes |= set(re.findall(r'extra=\{"code": "(\w+)"', text))
        codes |= set(re.findall(r'AgentResponseError\(\s*code="(\w+)"', text))
        codes |= set(re.findall(r'\bcode = "(\w+)" if', text))
        codes |= set(re.findall(r'\belse "(\w+)"\n\s*error = AgentResponseError', text))
        codes |= set(re.findall(r'^[A-Z_]+ = "(no_assistant_available)"', text, re.M))
    # The schema documents the vocabulary of a failed answer's `code`.
    schema = (API / "schemas" / "agent_sessions.py").read_text(encoding="utf-8")
    documented = re.search(r"#: ((?:`\w+`,? ?)+)\.\n\s+code: str", schema)
    assert documented, "AgentResponseError.code no longer documents its vocabulary"
    codes |= set(re.findall(r"`(\w+)`", documented.group(1)))
    return codes - ACTION_CODES


def _catalogue_codes(name: str) -> set[str]:
    return set(re.findall(r'"ask\.error\.(\w+)"', (I18N / name).read_text(encoding="utf-8")))


def test_the_enumeration_finds_the_codes_the_api_names() -> None:
    codes = _api_codes()
    # A scan that finds nothing would pass every other test here: pin the ones known to exist.
    assert {
        "budget_exceeded",
        "budget_exhausted",
        "model_error",
        "max_turns",
        "tool_calls_exceeded",
        "cancelled",
        "no_assistant_available",
        "assistant_unavailable",
        "turn_limit_reached",
        "turn_running",
        "turn_on_another_replica",
        "runner_turn_not_served",
    } <= codes


def test_every_conversation_error_code_has_a_message_in_english_and_in_french() -> None:
    codes = _api_codes()
    missing_en = sorted(codes - _catalogue_codes("en.ts"))
    missing_fr = sorted(codes - _catalogue_codes("fr.ts"))
    assert not missing_en, f"no English message (ask.error.<code> in en.ts) for: {missing_en}"
    assert not missing_fr, f"no French message (ask.error.<code> in fr.ts) for: {missing_fr}"


def test_the_consoles_table_lists_exactly_those_codes_and_the_generic_message_exists() -> None:
    listed = set(re.findall(r'^  "(\w+)",$', ASK_ERRORS.read_text(encoding="utf-8"), re.M))
    assert listed == _api_codes() | RUNNER_CODES | CLIENT_ONLY
    for catalogue in ("en.ts", "fr.ts"):
        assert _catalogue_codes(catalogue) == listed | {"unknown"}


def test_the_runner_codes_are_the_ones_the_platform_says() -> None:
    said = (API / "services" / "runner_turns.py").read_text(encoding="utf-8") + (
        API / "schemas" / "agent_sessions.py"
    ).read_text(encoding="utf-8")
    named = {code for code in RUNNER_CODES if f'"{code}"' in said}
    assert named == RUNNER_CODES - {"runner_unsupported"}
    for catalogue in ("en.ts", "fr.ts"):
        assert _catalogue_codes(catalogue) >= RUNNER_CODES


def _emitted_by_runner_turns() -> set[str]:
    """Every code a runner-placed turn can end with: constants, literal codes, the runner statuses."""
    text = (API / "services" / "runner_turns.py").read_text(encoding="utf-8")
    # The constants from `OFFLINE` on are the codes (those above are a record type and a mode).
    constants = text[text.index("\nOFFLINE: Final") :]
    codes = set(re.findall(r'^[A-Z_]+: Final = "(\w+)"$', constants, re.M))
    codes |= set(re.findall(r'code="(\w+)"', text)) | set(re.findall(r'"code": "(\w+)"', text))
    codes |= {"agent_error"}  # `code = "agent_error" if body.status == "failed" else body.status`
    schema = (API / "schemas" / "agent_sessions.py").read_text(encoding="utf-8")
    statuses = re.search(r'status: Literal\[\s*"answered",((?:\s*"\w+",)+)\s*\]', schema)
    assert statuses, "the runner result's status vocabulary moved"
    codes |= set(re.findall(r'"(\w+)"', statuses.group(1))) - {"failed"}
    # Prove the scan sees the ones a person met as the generic message.
    assert {"timeout", "not_ready", "lease_lost", "agent_error"} <= codes
    return codes - RUNNER_NOT_SHOWN


def test_every_code_a_runner_turn_can_end_with_has_a_message() -> None:
    table = set(re.findall(r'^  "(\w+)",$', ASK_ERRORS.read_text(encoding="utf-8"), re.M))
    emitted = _emitted_by_runner_turns()
    assert emitted <= table, f"a runner turn can end with no message: {sorted(emitted - table)}"
    for catalogue in ("en.ts", "fr.ts"):
        assert emitted <= _catalogue_codes(catalogue)

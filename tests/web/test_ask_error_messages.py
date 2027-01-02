"""S63-47: every conversation error code has a plain-language message, in English and French.

The API names why a turn did not go through with a stable `code`: the `code` of a problem (409s of the
conversation routes and services), the `error.code` of a failed answer (`AgentResponseError`), and the code
the stream's `error` event carries. The console shows a person-sized message for each (`ask.error.<code>` in
`apps/web/src/lib/i18n/{en,fr}.ts`, mapped by `apps/web/src/lib/ask-errors.ts`). This test reads the API's
sources for those codes and fails when one has no message in a language, or the console's table lists one
the API never says (a stale entry), apart from the ones only the client can tell (a lost network,
a failed lookup, the HTTP statuses 401, 403 and 404).
"""

from __future__ import annotations

import ast
import pathlib
import re

from tranibor_core import lent_turn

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
    API / "services" / "discussion_images.py",
    API / "services" / "discussion_mentions.py",
    API / "routers" / "conversations.py",
    API / "routers" / "assistant_conversations.py",
    API / "schemas" / "agent_sessions.py",
    API / "turn_checks.py",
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
    # Confirming a proposed project or workflow copy (S63-103).
    "org_not_found",
    "project_not_found",
    "workflow_inactive",
    # A stored project proposal whose repositories no longer validate (S63-103, a defence).
    "repositories_refused",
    # Keeping a proposed skill (S109-11).
    "own_skills_off",
    "restricted_content",
    "skill_exists",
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

#: Why a turn on the AI account its person lent did not go through (ADR 0307): the core's constants, which the
#: API gives the turn in the place of the runner's words.
LENT_CODES = {lent_turn.LIMITED, lent_turn.SIGNED_OUT, lent_turn.FAILED}

#: Codes `runner_turns.py` raises that never reach the person's thread (a runner's post refused).
RUNNER_NOT_SHOWN = {"delta_out_of_order"}

#: Codes only the console can tell (it never receives them from the API).
CLIENT_ONLY = {"network_lost", "tool_failed", "no_access", "not_found"}


def _api_codes() -> set[str]:
    codes: set[str] = set()
    for path in CONVERSATION_SOURCES:
        text = path.read_text(encoding="utf-8")
        codes |= set(re.findall(r'extra=\{"code": "(\w+)"', text))
        codes |= set(re.findall(r'AgentResponseError\(\s*code="(\w+)"', text))
        codes |= set(re.findall(r'\bcode = "(\w+)" if', text))
        codes |= set(re.findall(r'\belse "(\w+)"\n\s*error = AgentResponseError', text))
        # A code raised through a module constant (`"code": MODEL_NOT_CHOOSABLE`): the constant's value.
        named = dict(re.findall(r'^([A-Z_]+) = "(\w+)"$', text, re.M))
        codes |= {named[c] for c in re.findall(r'"code": ([A-Z_]+)\b', text) if c in named}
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
        "model_not_choosable",
        "conversation_closed",
        "nothing_to_replace",
        "model_without_vision",
    } <= codes


def test_every_conversation_error_code_has_a_message_in_english_and_in_french() -> None:
    codes = _api_codes()
    missing_en = sorted(codes - _catalogue_codes("en.ts"))
    missing_fr = sorted(codes - _catalogue_codes("fr.ts"))
    assert not missing_en, f"no English message (ask.error.<code> in en.ts) for: {missing_en}"
    assert not missing_fr, f"no French message (ask.error.<code> in fr.ts) for: {missing_fr}"


def test_the_consoles_table_lists_exactly_those_codes_and_the_generic_message_exists() -> None:
    listed = set(re.findall(r'^  "(\w+)",$', ASK_ERRORS.read_text(encoding="utf-8"), re.M))
    assert listed == _api_codes() | RUNNER_CODES | LENT_CODES | CLIENT_ONLY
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


#: The 409s of the conversation sources that carry no `code` yet (S63-110), by file and the first 60
#: characters of the call: refusals the person cannot act on with a sentence of the catalogue (a stale
#: candidate, an assistant that is not configured, a hosted session that is not an Ask discussion). The list
#: only shrinks: a new uncoded 409 fails the test below and gets a code (and its message in both languages)
#: rather than a line here.
UNCODED_409 = {
    ("agent_sessions.py", "ApiError(409, 'Budget exhausted', f'the session does not ope"),
    ("agent_sessions.py", "conflict(f'session {record.id} is {record.status} ({record.r"),
    ("agent_sessions.py", "conflict(f'the provider `{provider.name}` has no key')"),
    ("agent_sessions.py", "conflict(str(refusal))"),
    ("conversation_candidates.py", "conflict(f'candidate {candidate_id} is already {row.candidat"),
    ("conversation_instructions.py", "ApiError(409, 'Assistant unavailable', f'the instructions of"),
    ("conversation_jobs.py", "conflict('this discussion has no assistant: it has no task t"),
    ("conversations.py", "conflict(f'no turn of conversation {conversation_id} is runn"),
}


def _uncoded_conflicts() -> set[tuple[str, str]]:
    """The 409s raised in the conversation sources without `extra={"code": ...}`: `conflict(...)` and
    `ApiError(409, ...)`, found in the syntax tree (a 409 split over several lines is still one call)."""
    found: set[tuple[str, str]] = set()
    for path in CONVERSATION_SOURCES:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
                continue
            first = node.args[0] if node.args else None
            raised = node.func.id == "conflict" or (
                node.func.id == "ApiError" and isinstance(first, ast.Constant) and first.value == 409
            )
            extra = next((k.value for k in node.keywords if k.arg == "extra"), None)
            coded = extra is not None and (
                not isinstance(extra, ast.Dict)
                or any(isinstance(k, ast.Constant) and k.value == "code" for k in extra.keys)
            )
            if raised and not coded:
                found.add((path.name, ast.unparse(node)[:60]))
    return found


def test_no_409_of_the_conversation_routes_is_left_without_a_code() -> None:
    """S63-110: the scan above sees the codes that exist; this one sees the 409s that have none, so a
    refusal added without a code (the console would say the generic message) is caught here."""
    found = _uncoded_conflicts()
    assert found, "the scan found no 409 at all: it no longer reads the sources"
    new = sorted(found - UNCODED_409)
    assert not new, f"a 409 without `extra={{'code': ...}}` (add a code and its messages): {new}"
    stale = sorted(UNCODED_409 - found)
    assert not stale, f"these 409s now carry a code or are gone: remove them from UNCODED_409: {stale}"

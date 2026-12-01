# SPDX-License-Identifier: Apache-2.0
"""The names the platform puts on the wire and in stored state, and their former twins (ADR 0226, R7).

ADR 0226 §4 gives every wire name a Tranibor twin. For a window of two minor versions the platform
**reads both** (accepts both on input, finds both in stored state) and **writes the new one**; it emits
both only where a reader of the former one exists outside the repository. This module is the one place
that spells both forms of each family, so no other module writes the former name by hand:

* (round R7, its window closed in 0.32.0: the new name only, read and written) headers
  `X-Tranibor-<Name>` (`header`, `read_header`); manifests `apiVersion: tranibor/v1` and
  `tranibor.dev/v1alpha1`, schema identifiers `tranibor.dev/schemas/*`; labels and annotations
  `tranibor.dev/<key>` (and the bare `tranibor/<key>`); identity provider groups `tranibor:<org>:<group>`;
  cookies `tranibor_<name>`; tracker markers `<!-- tranibor:<kind> -->` (and `[tranibor:<kind>]`); the MCP
  server's `name`, the A2A extension URI, the problem type URIs, the web fetch's tokens. What still reads
  a former `apiVersion` from storage, a recorded history or a signed archive is `recorded`;
* (R9a) the run workspace: `.tranibor/` inside a step's sandbox, formerly `.choregos/` (`run_path`,
  `run_paths`, `run_relative`); the stage documents' `schema`: `tranibor/<Name>/v1`, formerly
  `choregos/<Name>/v1` (`schema_id`, `schema_ids`).
* (round R9c) what the product shows, posts or loads at a tracker, a chat tool, a plugin or a subscriber:
  the A2A task's metadata key, the tracker comment command `/tranibor …`, the tracker state labels
  `tranibor:<state>` (and GitLab's scoped `tranibor::<state>`), the check runs `tranibor/<check>`, the
  chat buttons' `action_id`, the MCP client's `clientInfo.name`, the internal event types
  `tranibor.<object>.<event>` and the Python entry-point groups `tranibor.plugins`, `tranibor.migrations`
  and `tranibor.procedures`.

The former forms are removed in the minor that closes the window, in their own PR (ADR 0226 §1).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from importlib import metadata
from typing import Any

__all__ = [
    "A2A_METADATA_KEY",
    "A2A_METADATA_KEYS",
    "A2A_SKILL_FIELDS_EXTENSION",
    "ACCESS_KEY",
    "ANY_MARKER",
    "API_VERSION",
    "CHAT_ACTION_PREFIXES",
    "COMMAND_WORDS",
    "EVENT_TYPE_PREFIX",
    "EVENT_TYPE_PREFIXES",
    "FORMER_A2A_METADATA_KEY",
    "FORMER_EVENT_TYPE_PREFIX",
    "FORMER_NAME",
    "FORMER_RUN_DIRECTORY",
    "GROUP_PREFIX",
    "GROUP_PREFIXES",
    "KUBE_API_VERSION",
    "MCP_CLIENT_NAME",
    "MCP_SERVER_NAME",
    "NAME",
    "PLATFORM_KEY_PREFIXES",
    "PROBLEM_BASE",
    "ROBOTS_TOKENS",
    "RUN_DIRECTORIES",
    "RUN_DIRECTORY",
    "SCHEMA_ID_BASE",
    "STATE_LABEL_PREFIXES",
    "a2a_metadata",
    "carries_marker",
    "chat_action",
    "chat_action_name",
    "check_names",
    "cookie",
    "entry_point_groups",
    "entry_points",
    "event_type",
    "event_type_twins",
    "former_label",
    "group",
    "group_org_and_name",
    "has_marker",
    "header",
    "is_api_version",
    "is_kube_api_version",
    "is_state_label",
    "label",
    "labels_with_former",
    "marker",
    "read_a2a_metadata",
    "read_access",
    "read_header",
    "read_label",
    "run_path",
    "run_paths",
    "run_relative",
    "schema_id",
    "schema_ids",
    "state_label",
    "state_label_twins",
    "strip_group_prefix",
]

NAME = "tranibor"
FORMER_NAME = "choregos"

# ─── headers ────────────────────────────────────────────────────────────────────────────────────────

_HEADER_PREFIX = "X-Tranibor-"


def header(name: str) -> str:
    """`X-Tranibor-<name>`: the header the platform sends and reads (`header("Secret")`)."""
    return f"{_HEADER_PREFIX}{name}"


def read_header(headers: Mapping[str, str], name: str, default: str = "") -> str:
    """The value of the header `X-Tranibor-<name>`, else `default`.

    `headers` may be case-insensitive (Starlette's, httpx's) or a plain mapping in any case: the lookup
    compares lowercased names. An empty value counts as absent. The former `X-Choregos-<name>` is not
    read since 0.32.0 (ADR 0226, R7): a sender that still writes it is not authenticated by it.
    """
    wanted = header(name).lower()
    for key, value in headers.items():
        if key.lower() == wanted and value:
            return value
    return default


#: The platform's own key on an entry of a run's tool list (ADR 0122): `x-tranibor-access`. The former
#: `x-choregos-access` is neither listed nor read since 0.32.0 (ADR 0226, R7).
ACCESS_KEY = "x-tranibor-access"
PLATFORM_KEY_PREFIXES = ("x-tranibor-",)


def read_access(entry: Mapping[str, object]) -> object:
    """The access a tool entry declares under `x-tranibor-access` (`None` when it declares none)."""
    return entry.get(ACCESS_KEY)


# ─── manifests ──────────────────────────────────────────────────────────────────────────────────────

#: The `apiVersion` of the platform's own documents (a workflow, a project, a plugin, a procedure...).
#: The former `choregos/v1` is refused on a document sent to the platform since 0.32.0 (ADR 0226, R7);
#: what reads it from storage, a recorded history or a signed archive is `tranibor_contracts.recorded`.
API_VERSION = "tranibor/v1"
#: The `apiVersion` of the Kubernetes-shaped documents (`kind: Plugin`, `kind: AgentProfile`...).
KUBE_API_VERSION = "tranibor.dev/v1alpha1"
#: The base of the JSON schemas' `$id`.
SCHEMA_ID_BASE = "https://tranibor.dev/schemas/"


def is_api_version(value: object) -> bool:
    """Whether `value` is the platform's `apiVersion`."""
    return value == API_VERSION


def is_kube_api_version(value: object) -> bool:
    """Whether `value` is the Kubernetes-shaped `apiVersion`."""
    return value == KUBE_API_VERSION


# ─── labels and annotations ─────────────────────────────────────────────────────────────────────────


def label(key: str, *, domain: bool = True) -> str:
    """`tranibor.dev/<key>` (or `tranibor/<key>` with `domain=False`, the bare family of the runner's
    jobs: `tranibor/work-item`, `tranibor/run-id`, `tranibor/project`)."""
    return f"{NAME}.dev/{key}" if domain else f"{NAME}/{key}"


def former_label(key: str, *, domain: bool = True) -> str:
    """The former key of `label(key)`. Round R7 no longer writes or selects on any (since 0.32.0); the
    runner pod's and the sandbox's own labels (`sandbox`, `queued`, `assigned-at`) are round R9b's."""
    return f"{FORMER_NAME}.dev/{key}" if domain else f"{FORMER_NAME}/{key}"


_FAMILIES = {f"{NAME}.dev/": f"{FORMER_NAME}.dev/", f"{NAME}/": f"{FORMER_NAME}/"}


def labels_with_former(labels: Mapping[str, str]) -> dict[str, str]:
    """`labels`, each `tranibor.dev/*` and `tranibor/*` key also written under its former key: what round
    R9b still writes on the runner pod and the sandbox (`sandbox`, `queued`, `assigned-at`). Round R7's
    labels (`run-id`, `project`, `work-item`, `plugin`, `server`, `org`...) are written new only since 0.32.0.
    """
    out = dict(labels)
    for key, value in labels.items():
        for new, former in _FAMILIES.items():
            if key.startswith(new):
                out.setdefault(former + key.removeprefix(new), value)
                break
    return out


def read_label(labels: Mapping[str, str] | None, key: str, *, domain: bool = True) -> str | None:
    """The value of the label `label(key)`; the former key is not read since 0.32.0 (ADR 0226, R7)."""
    if not labels:
        return None
    return labels.get(label(key, domain=domain))


# ─── identity provider groups ───────────────────────────────────────────────────────────────────────

#: An identity provider's group namespaced for an organisation: `tranibor:<org>:<group>`, the only one the
#: platform emits since 0.32.0 (ADR 0226, R7: its own producers no longer emit the former beside it).
GROUP_PREFIX = f"{NAME}:"
#: The prefixes READ. The former `choregos:<org>:<group>` stays read after the window: the chart's embedded
#: identity provider (`charts/tranibor/charts/keycloak`) imports its realm's groups under it, once, and a
#: realm already imported keeps them (it is the identity provider's stored state, ADR 0226 §6). It is
#: removed only with a migration of those groups.
GROUP_PREFIXES = (GROUP_PREFIX, f"{FORMER_NAME}:")


def group(org: str, name: str) -> str:
    """`tranibor:<org>:<name>`."""
    return f"{GROUP_PREFIX}{org}:{name}"


def strip_group_prefix(value: str) -> str | None:
    """`<org>:<group>` for a namespaced group under either prefix read, `None` for any other group."""
    for prefix in GROUP_PREFIXES:
        if value.startswith(prefix):
            return value.removeprefix(prefix)
    return None


def group_org_and_name(value: str) -> tuple[str, str] | None:
    """`(org, group)` of a namespaced group (`tranibor:acme:architects`), `None` otherwise."""
    rest = strip_group_prefix(value)
    if rest is None:
        return None
    org, sep, name = rest.partition(":")
    if not sep or not org or not name:
        return None
    return org, name


# ─── cookies ────────────────────────────────────────────────────────────────────────────────────────


def cookie(name: str) -> str:
    """`tranibor_<name>`: the cookie the platform sets and reads (`cookie("session")`). The former
    `choregos_<name>` is not read since 0.32.0 (ADR 0226, R7)."""
    return f"{NAME}_{name}"


# ─── tracker markers ────────────────────────────────────────────────────────────────────────────────


def marker(kind: str, *, html: bool = True) -> str:
    """`<!-- tranibor:<kind> -->` (or `[tranibor:<kind>]` with `html=False`, for a tracker whose
    comments are not Markdown)."""
    return f"<!-- {NAME}:{kind} -->" if html else f"[{NAME}:{kind}]"


def has_marker(text: str | None, kind: str, *, html: bool = True) -> bool:
    """Whether `text` carries the marker `kind`. A comment written under the former `choregos:` marker is
    not the platform's since 0.32.0 (ADR 0226, R7): it is left as it is."""
    return bool(text) and marker(kind, html=html) in (text or "")


def carries_marker(text: str | None, written: str) -> bool:
    """Whether `text` carries the marker `written`: how a status comment is found and rewritten in place,
    never duplicated."""
    return bool(text) and written in (text or "")


#: `<!-- tranibor:<anything> -->`: the platform's own comment, whatever its kind.
ANY_MARKER = re.compile(rf"<!-- {NAME}:[^>]*-->")

# ─── MCP, A2A, problems, the web fetch ──────────────────────────────────────────────────────────────

#: The MCP server's `name` in `initialize` (its `title` is the visible name).
MCP_SERVER_NAME = NAME
#: The A2A extension that carries a skill's fields (ADR 0156). The former `https://choregos.dev/…` URI is
#: neither announced nor read since 0.32.0 (ADR 0226, R7).
A2A_SKILL_FIELDS_EXTENSION = "https://tranibor.dev/a2a/extensions/skill-fields/v1"
#: The base of the problem type URIs (RFC 9457) the API answers with.
PROBLEM_BASE = "https://tranibor.dev/problems/"
#: The robots.txt tokens of the web fetch, the knowledge crawler's first. Only these are honoured since
#: 0.32.0 (ADR 0226, R7): a site's rules keyed on the former tokens no longer apply.
ROBOTS_TOKENS = ("TraniborKnowledge", "Tranibor")

# ─── the run workspace and the stage documents (R9a) ───────────────────────────────────────────────

#: The directory the runner keeps a step's files in, inside the step's sandbox (`task.md`, `inputs/`,
#: `fields.json`, `result.json`, `job.json`, `outputs/`, `knowledge/`...). The runner writes the new one;
#: for the window it also lays what an agent or a job READS under the former one, and reads what they
#: WRITE under the new one first, then the former: an agent built on an older SDK, or a job image built
#: outside the repository, still knows only the former.
RUN_DIRECTORY = ".tranibor"
FORMER_RUN_DIRECTORY = ".choregos"
RUN_DIRECTORIES = (RUN_DIRECTORY, FORMER_RUN_DIRECTORY)


def run_path(name: str) -> str:
    """`.tranibor/<name>` (`run_path("result.json")`), relative to the workspace."""
    return f"{RUN_DIRECTORY}/{name}"


def run_paths(name: str) -> tuple[str, str]:
    """Both paths of one file of the run workspace, the new one first."""
    return run_path(name), f"{FORMER_RUN_DIRECTORY}/{name}"


def run_relative(path: str) -> str | None:
    """What `path` names under either run directory (`"result.json"` for `.choregos/result.json`, `""` for
    the directory itself), `None` for a path outside both. `path` is relative to the workspace, in POSIX
    form; a leading `./` is ignored."""
    normalized = path.removeprefix("./")
    for directory in RUN_DIRECTORIES:
        if normalized == directory:
            return ""
        if normalized.startswith(f"{directory}/"):
            return normalized[len(directory) + 1 :]
    return None


def schema_id(name: str) -> str:
    """`tranibor/<name>/v1`: the `schema` of a stage document the platform writes (`StageResult`...)."""
    return f"{NAME}/{name}/v1"


def schema_ids(name: str) -> tuple[str, str]:
    """Both ids of one stage document, the new one first: either is accepted on input, and a stored
    document keeps the one it was written with."""
    return schema_id(name), f"{FORMER_NAME}/{name}/v1"


# ─── round R9c: what the product shows, posts and loads ─────────────────────────────────────────────


def _twin_prefix(value: str, new: str, former: str) -> tuple[str, ...]:
    """Both forms of `value` when it starts with `new` or `former`, the new one first; else itself."""
    if value.startswith(new):
        return value, former + value.removeprefix(new)
    if value.startswith(former):
        return new + value.removeprefix(former), value
    return (value,)


#: The key of the platform's own block in an A2A task's (and artefact's, and message's) `metadata`. Clients
#: of the previous release read `metadata.choregos`, so the A2A door writes the block under both keys for
#: the window, and reads a caller's under either.
A2A_METADATA_KEY = NAME
FORMER_A2A_METADATA_KEY = FORMER_NAME
A2A_METADATA_KEYS = (A2A_METADATA_KEY, FORMER_A2A_METADATA_KEY)


def a2a_metadata(block: Mapping[str, Any]) -> dict[str, Any]:
    """`{"tranibor": block, "choregos": block}`: the platform's block of an A2A `metadata`, under both keys
    (two equal copies, so a client that reads either finds the same values)."""
    return {A2A_METADATA_KEY: dict(block), FORMER_A2A_METADATA_KEY: dict(block)}


def read_a2a_metadata(meta: Mapping[str, Any] | None) -> dict[str, Any]:
    """The platform's block of an A2A `metadata` under its new key, else its former one, else `{}`."""
    for key in A2A_METADATA_KEYS:
        block = (meta or {}).get(key)
        if isinstance(block, Mapping):
            return dict(block)
    return {}


#: The word of a tracker comment command: `/tranibor approve`, formerly `/choregos approve` (both parsed).
COMMAND_WORDS = (NAME, FORMER_NAME)

#: A tracker state label: `tranibor:<state>` (GitLab's scoped `tranibor::<state>` starts the same way),
#: formerly `choregos:<state>`. Labels are stored state at the tracker: an issue labelled before the
#: upgrade keeps its former label until its next state change, which removes it with the previous one.
STATE_LABEL_PREFIXES = (f"{NAME}:", f"{FORMER_NAME}:")


def state_label(state: str) -> str:
    """`tranibor:<state>`: the label a state the workflow does not label itself is written under."""
    return f"{NAME}:{state}"


def is_state_label(name: str) -> bool:
    """Whether a tracker label is a platform state label, under either prefix (`:` or GitLab's `::`)."""
    return name.startswith(STATE_LABEL_PREFIXES)


def state_label_twins(name: str) -> tuple[str, ...]:
    """Both forms of a state label (`tranibor:implement`, `choregos:implement`), the new one first; a label
    under neither prefix is its own only form."""
    return _twin_prefix(name, f"{NAME}:", f"{FORMER_NAME}:")


def check_names(check: str) -> tuple[str, str]:
    """`(tranibor/<check>, choregos/<check>)`: a check run or commit status the platform posts on a pull
    request. Both are posted for the window, because a branch protection may require the former by name."""
    return f"{NAME}/{check}", f"{FORMER_NAME}/{check}"


#: The `action_id` prefix of a chat message's buttons (Slack): `tranibor:<id>`, formerly `choregos:<id>`.
CHAT_ACTION_PREFIXES = (f"{NAME}:", f"{FORMER_NAME}:")


def chat_action(action: str) -> str:
    """`tranibor:<action>`: the `action_id` the platform gives a button it posts."""
    return f"{NAME}:{action}"


def chat_action_name(action_id: str) -> str | None:
    """The platform's action of a button's `action_id` under either prefix (a message posted before the
    upgrade carries the former), `None` for a button that is not the platform's."""
    for prefix in CHAT_ACTION_PREFIXES:
        if action_id.startswith(prefix):
            return action_id.removeprefix(prefix)
    return None


#: The `clientInfo.name` the platform's MCP client announces to a server.
MCP_CLIENT_NAME = NAME

#: An internal event's type (CloudEvents `type`): `tranibor.<object>.<event>`, formerly `choregos.…`.
#: Events are emitted under the new type only; an event stored or published under the former one is read
#: as the new one (`event_type`), and a filter written with either spelling matches both.
EVENT_TYPE_PREFIX = f"{NAME}."
FORMER_EVENT_TYPE_PREFIX = f"{FORMER_NAME}."
EVENT_TYPE_PREFIXES = (EVENT_TYPE_PREFIX, FORMER_EVENT_TYPE_PREFIX)


def event_type(value: object) -> str:
    """The type `value` under its new name (`choregos.run.finished` -> `tranibor.run.finished`); any other
    string as it is."""
    text = str(value)
    if text.startswith(FORMER_EVENT_TYPE_PREFIX):
        return EVENT_TYPE_PREFIX + text.removeprefix(FORMER_EVENT_TYPE_PREFIX)
    return text


def event_type_twins(value: object) -> tuple[str, ...]:
    """Both spellings of an event type, the new one first: what a query on stored events matches, since
    rows written before the upgrade carry the former."""
    return _twin_prefix(event_type(value), EVENT_TYPE_PREFIX, FORMER_EVENT_TYPE_PREFIX)


def entry_point_groups(group: str) -> tuple[str, ...]:
    """Both names of a Python entry-point group (`tranibor.plugins`, `choregos.plugins`), the new first."""
    return _twin_prefix(group, f"{NAME}.", f"{FORMER_NAME}.")


def entry_points(group: str) -> list[metadata.EntryPoint]:
    """The entry points of `group` under its new name and its former one, the new group first, each name
    once: a package installed from outside the repository may still register under the former group, and
    one that registers under both is loaded once."""
    found: list[metadata.EntryPoint] = []
    seen: set[str] = set()
    for name in entry_point_groups(group):
        for point in metadata.entry_points(group=name):
            if point.name not in seen:
                seen.add(point.name)
                found.append(point)
    return found

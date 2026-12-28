# SPDX-License-Identifier: Apache-2.0
"""Assistants a plugin ships (ADR 0133): what `assistant.schema.json` cannot say.

The schema refuses a write without approval, an inline approval under the service identity, a
`user_subject` memory without a subject, personal data without a retention and an erasure mode, and a
name that is not English snake_case (validation rules 4, 5, 6 and 8). This module checks the rest,
against the plugin the assistant ships in:

1. `agent` names an agent of the plugin whose runtime is `prompt` or `hosted` (an `acp` agent needs a
   repository and a work item);
2. every `{{ config.<key> }}` of the agent's instructions is a property of `config_schema`;
3. every connector of the agent's `mcp_servers` is a declared need, and every tool it grants an
   operation of that need (a pattern is refused: an assistant's tools are a closed list);
5. a `user_subject` memory has a resolver: `none` (a public subject), a need marked `subject_resolver`,
   or, unnamed, at least one such need;
7. a task reads only `access: read` needs, and one that runs without the person (a schedule, a poll, an event)
   reads their identity's needs only under `delegation: read_only` (ADR 0137);

plus: names unique within their list, a prompt's `{argument}` placeholders declared, a launch's `input_schema`
a valid JSON Schema and no need called `launch` beside launches (ADR 0158: their tools are `launch__<name>`),
and every file the assistant names (a knowledge seed with its `knowledge.yaml`, a task's workflow, an eval
suite) present. A knowledge item that is a binding need (`bind`, ADR 0159) names no file: the installation
binds it to the organisation's bases, and the schema keeps it apart from a seed.
An eval suite is also read: the loader holds it to `conversation-evals.schema.json`, and `check_suite` to
the assistant's tools (ADR 0140). Each problem names the file and the JSON path of the field.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from ..applications import APPLICATION_TOOL
from ..conversation_evals import ARTIFACT_TOOLS, shape_problems, tools_named
from ..dsl.parser import parse_workflow
from ..errors import ValidationError

#: A connector's operation as a discussion names it: `<connector>__<operation>`.
_CONNECTOR_TOOL = re.compile(r"[a-z][a-z0-9_]*__[a-z][a-z0-9_]*")
#: `{{ config.company_name }}`, `{{config.x}}`, `{{ config.x | default(...) }}`.
CONFIG_REFERENCE = re.compile(r"\{\{[^}]*?\bconfig\.([A-Za-z_][A-Za-z0-9_]*)")
#: `{person}` in a prompt's message; `{{` is not a placeholder.
PROMPT_PLACEHOLDER = re.compile(r"(?<!\{)\{([a-z][a-z0-9_]*)\}(?!\})")
#: The runtimes a conversation can serve (ADR 0080).
CONVERSATIONAL_RUNTIMES = ("prompt", "hosted")
#: A subject that needs no resolver: any well-formed key is accepted (ADR 0136).
PUBLIC_SUBJECT = "none"
#: The tools the platform offers to every conversation (ADR 0235), named in a suite as the chat names them:
#: the MCP door's readers (`platform_<reader>`, S63-45), the knowledge tools
#: (`knowledge_<operation>`) and the web tools (`web_search`, `web_fetch`,
#: ADR 0238, S63-81). An assistant declares no need for them, so a suite may name them without a
#: `tools` entry. A test of the API pins this list to the services that offer them.
PLATFORM_TOOLS = frozenset(
    f"platform_{reader}"
    for reader in (
        "list_projects",
        "search_work_items",
        "get_work_item",
        "whats_waiting",
        "project_overview",
        "whats_changed",
        "read_artifact",
        "summarize_run",
        "get_pending_decision",
        "describe_workflow",
        "list_workflows",
        "docs_search",
        "docs_read",
        "search_code",
        "list_code",
        "read_code",
    )
) | {"knowledge_search", "knowledge_get", "knowledge_list", "web_search", "web_fetch"}
#: The tool a conversation is offered when its assistant declares tasks (`run_task`, S63-13): its run, or
#: the proposal the person confirms (ADR 0239). The API's `conversation_tasks.TOOL` is the same name.
TASK_TOOL = "run_task"
#: What the house assistant is offered to open what a message names and to use a skill (ADR 0362).
SKILL_TOOLS = frozenset({"open_object", "use_skill", "find_skill", "propose_skill"})
#: The need name a launch's tools would collide with (`launch__<name>`, ADR 0158).
LAUNCH_PREFIX = "launch"
#: The file a knowledge seed holds at its root (the `KnowledgeBase` format templates use).
SEED_MANIFEST = "knowledge.yaml"


def named_files(doc: Any) -> tuple[list[str], list[str]]:
    """The files and the directories a (possibly invalid) assistant document names, so that the plugin
    packs and digests them: task workflows and eval suites, knowledge seeds. Anything malformed is left
    out here and reported by `check`."""
    files: list[str] = []
    directories: list[str] = []
    if not isinstance(doc, dict):
        return files, directories
    for task in _mappings(doc.get("tasks")):
        if isinstance(task.get("workflow"), str):
            files.append(task["workflow"])
    files.extend(ref for ref in doc.get("evals") or [] if isinstance(ref, str))
    for base in _mappings(doc.get("knowledge")):
        if isinstance(base.get("seed"), str):
            directories.append(base["seed"])
    return files, directories


def check(
    doc: dict[str, Any],
    ref: str,
    agents: dict[str, dict[str, Any]],
    root: Path,
    target: Any,
    problems: list[str],
) -> None:
    """Rules 1, 2, 3, 5 and 7 and the files, for a schema-valid assistant `doc` read from `ref`.
    `target(root, ref, problems)` resolves a path inside the plugin (or reports it)."""
    needs = _needs(doc, ref, problems)
    _unique(doc, ref, problems)
    agent = _agent(doc, ref, agents, problems)
    if agent is not None:
        spec = agent.get("spec") or {}
        _config_references(doc, ref, spec, problems)
        _agent_tools(ref, spec, needs, problems)
    _memory_resolvers(doc, ref, needs, problems)
    _tasks(doc, ref, needs, problems)
    _prompts(doc, ref, problems)
    _launches(doc, ref, needs, problems)
    _files(doc, ref, root, target, problems)


def _mappings(value: Any) -> list[dict[str, Any]]:
    return [item for item in value or [] if isinstance(item, dict)] if isinstance(value, list) else []


def _needs(doc: dict[str, Any], ref: str, problems: list[str]) -> dict[str, dict[str, Any]]:
    needs: dict[str, dict[str, Any]] = {}
    for index, tool in enumerate(_mappings(doc.get("tools"))):
        name = str(tool["need"])
        if name in needs:
            problems.append(f"{ref}:tools/{index}/need: the need `{name}` is declared twice")
        needs[name] = tool
    return needs


def _unique(doc: dict[str, Any], ref: str, problems: list[str]) -> None:
    lists = {
        "memory": _mappings(doc.get("memory")),
        "knowledge": _mappings(doc.get("knowledge")),
        "tasks": _mappings(doc.get("tasks")),
        "launches": _mappings(doc.get("launches")),
        "surfaces/mcp/prompts": _mappings(((doc.get("surfaces") or {}).get("mcp") or {}).get("prompts")),
    }
    for where, items in lists.items():
        seen: set[str] = set()
        for index, item in enumerate(items):
            if "name" not in item:
                continue  # a `{reach: person}` knowledge item has no name (S63-71)
            name = str(item["name"])
            if name in seen:
                problems.append(f"{ref}:{where}/{index}/name: `{name}` is declared twice")
            seen.add(name)


def _agent(
    doc: dict[str, Any], ref: str, agents: dict[str, dict[str, Any]], problems: list[str]
) -> dict[str, Any] | None:
    slug = str(doc["agent"])
    entry = agents.get(slug)
    if entry is None:
        problems.append(f"{ref}:agent: `{slug}` is not an agent of this plugin (`contents.agents`)")
        return None
    agent: dict[str, Any] = entry["agent"]
    runtime = ((agent.get("spec") or {}).get("runtime") or {}).get("kind", "acp")
    if runtime not in CONVERSATIONAL_RUNTIMES:
        problems.append(
            f"{ref}:agent: `{slug}` runs as `{runtime}`; an assistant's agent runs as `prompt` or `hosted` "
            "(an `acp` agent needs a repository and a work item)"
        )
        return None
    return agent


def _config_references(doc: dict[str, Any], ref: str, spec: dict[str, Any], problems: list[str]) -> None:
    declared = set(((doc.get("config_schema") or {}).get("properties") or {}).keys())
    for key in sorted(set(CONFIG_REFERENCE.findall(str(spec.get("instructions") or "")))):
        if key not in declared:
            problems.append(
                f"{ref}:config_schema: the agent's instructions read `config.{key}`, which `config_schema` "
                "does not declare"
            )


def _agent_tools(
    ref: str, spec: dict[str, Any], needs: dict[str, dict[str, Any]], problems: list[str]
) -> None:
    for index, server in enumerate(_mappings(spec.get("mcp_servers"))):
        connector = str(server.get("connector"))
        need = needs.get(connector)
        if need is None:
            problems.append(
                f"{ref}:tools: the agent calls `{connector}` (`mcp_servers/{index}`), which no need declares"
            )
            continue
        operations = set(need["operations"])
        for tool in server.get("tools") or []:
            name = str(tool.get("name") if isinstance(tool, dict) else tool)
            if name not in operations:
                problems.append(
                    f"{ref}:tools: the agent calls `{connector}__{name}` (`mcp_servers/{index}`), "
                    f"which is not an operation of the need `{connector}`"
                )


def _memory_resolvers(
    doc: dict[str, Any], ref: str, needs: dict[str, dict[str, Any]], problems: list[str]
) -> None:
    resolvers = {name for name, tool in needs.items() if tool.get("subject_resolver")}
    for index, space in enumerate(_mappings(doc.get("memory"))):
        if space.get("scope") != "user_subject":
            continue
        resolver = (space.get("subject") or {}).get("resolver")
        where = f"{ref}:memory/{index}/subject/resolver"
        if resolver == PUBLIC_SUBJECT:
            continue
        if resolver is None and not resolvers:
            problems.append(
                f"{where}: a `user_subject` memory needs a need marked `subject_resolver: true`, or "
                "`resolver: none` for a public subject"
            )
        elif resolver is not None and resolver not in resolvers:
            problems.append(f"{where}: `{resolver}` is not a need marked `subject_resolver: true`")


def _tasks(doc: dict[str, Any], ref: str, needs: dict[str, dict[str, Any]], problems: list[str]) -> None:
    for index, task in enumerate(_mappings(doc.get("tasks"))):
        # A task triggered only on demand runs with the session's identity: it needs no delegation.
        on_demand = all(trigger.get("kind") == "on_demand" for trigger in task["triggers"])
        delegated = task["delegation"] == "read_only" or on_demand
        asks_the_conversation = task.get("confirm") == "proposal" or "conversation" in (
            task.get("deliver") or []
        )
        if asks_the_conversation and not any(t.get("kind") == "on_demand" for t in task["triggers"]):
            problems.append(
                f"{ref}:tasks/{index}: `confirm: proposal` and the `conversation` delivery belong to a run "
                "started from a conversation: the task needs an `on_demand` trigger (S63-75)"
            )
        if task.get("confirm") == "proposal" and not on_demand:
            problems.append(
                f"{ref}:tasks/{index}: every trigger of a `confirm: proposal` task must be `on_demand`: "
                "a schedule or a poll would start it with no person's confirmation (S63-75)"
            )
        for position, name in enumerate(task.get("needs") or []):
            _task_need(f"{ref}:tasks/{index}/needs/{position}", str(name), delegated, needs, problems)
        for position, trigger in enumerate(task["triggers"]):
            pointer = trigger.get("idempotency")
            if trigger.get("kind") == "trigger" and isinstance(pointer, str) and not pointer.startswith("/"):
                problems.append(
                    f"{ref}:tasks/{index}/triggers/{position}/idempotency: `{pointer}` is not a JSON "
                    "pointer (it starts with `/`)"
                )
            operation = trigger.get("operation")
            if not isinstance(operation, str):
                continue
            where = f"{ref}:tasks/{index}/triggers/{position}/operation"
            name, _, op = operation.partition("__")
            if _task_need(where, name, delegated, needs, problems) and op not in needs[name]["operations"]:
                problems.append(f"{where}: `{op}` is not an operation of the need `{name}`")


def _task_need(
    where: str, name: str, delegated: bool, needs: dict[str, dict[str, Any]], problems: list[str]
) -> bool:
    need = needs.get(name)
    if need is None:
        problems.append(f"{where}: `{name}` is not a declared need")
        return False
    if need["access"] != "read":
        problems.append(f"{where}: a task reads only; `{name}` is a write need (a write becomes a proposal)")
    elif not delegated and need["identity"] != "service":
        problems.append(
            f"{where}: `{name}` is read with the person's identity, which a task that runs without the "
            "person needs `delegation: read_only` for (ADR 0137)"
        )
    return True


def _prompts(doc: dict[str, Any], ref: str, problems: list[str]) -> None:
    prompts = _mappings(((doc.get("surfaces") or {}).get("mcp") or {}).get("prompts"))
    for index, prompt in enumerate(prompts):
        declared = {str(a["name"]) for a in _mappings(prompt.get("arguments"))}
        for name in sorted(set(PROMPT_PLACEHOLDER.findall(str(prompt["message"]))) - declared):
            problems.append(
                f"{ref}:surfaces/mcp/prompts/{index}/message: `{{{name}}}` is not an argument of the prompt"
            )


def _launches(doc: dict[str, Any], ref: str, needs: dict[str, dict[str, Any]], problems: list[str]) -> None:
    """ADR 0158: a launch's `input_schema` is a JSON Schema the confirmation can validate against, and no need
    is called `launch`, whose operations would be named like the launches' tools."""
    launches = _mappings(doc.get("launches"))
    if launches and LAUNCH_PREFIX in needs:
        problems.append(
            f"{ref}:tools: a need may not be called `{LAUNCH_PREFIX}` in an assistant that declares launches "
            "(their tools are `launch__<name>`)"
        )
    for index, launch in enumerate(launches):
        try:
            Draft202012Validator.check_schema(launch["input_schema"])
        except SchemaError as exc:
            problems.append(f"{ref}:launches/{index}/input_schema: not a valid JSON Schema ({exc.message})")


def _files(doc: dict[str, Any], ref: str, root: Path, target: Any, problems: list[str]) -> None:
    for index, task in enumerate(_mappings(doc.get("tasks"))):
        path = target(root, task["workflow"], problems)
        if path is not None and not path.is_file():
            problems.append(f"{ref}:tasks/{index}/workflow: `{task['workflow']}` is not a file of the plugin")
        elif path is not None:
            _check_workflow(path, f"{ref}:tasks/{index}/workflow", problems, task.get("deliver_outputs"))
    for index, suite in enumerate(doc.get("evals") or []):
        path = target(root, suite, problems)
        if path is not None and not path.is_file():
            problems.append(f"{ref}:evals/{index}: `{suite}` is not a file of the plugin")
    for index, base in enumerate(_mappings(doc.get("knowledge"))):
        if "seed" not in base:  # a binding need names no file: the installation binds it (ADR 0159)
            continue
        path = target(root, base["seed"], problems)
        if path is not None and not (path / SEED_MANIFEST).is_file():
            problems.append(
                f"{ref}:knowledge/{index}/seed: `{base['seed']}` is not a directory holding a {SEED_MANIFEST}"
            )


def _check_workflow(path: Path, ref: str, problems: list[str], deliver_outputs: Any = None) -> None:
    """A task's workflow must be a valid workflow (the workflow schema and the static rules): a stub that
    the scheduler could not publish is refused when the plugin is validated, not at the first run. A name of
    the task's `deliver_outputs` must be an output one of its steps declares, or one its `artifacts` types
    (#1739)."""
    try:
        workflow, _ = parse_workflow(path.read_text(encoding="utf-8"), recorded=True)
    except ValidationError as exc:
        problems.extend(f"{ref}: {issue.message} ({issue.path or '/'})" for issue in exc.issues)
        return
    except (OSError, UnicodeDecodeError) as exc:
        problems.append(f"{ref}: cannot be read ({exc})")
        return
    if not isinstance(deliver_outputs, list):
        return
    declared = {str(name) for step in workflow.transitions for name in step.outputs} | set(
        workflow.artifacts or {}
    )
    for name in deliver_outputs:
        if name not in declared:
            problems.append(
                f"{ref.removesuffix('/workflow')}/deliver_outputs: `{name}` is not an output of the task's "
                f"workflow ({', '.join(sorted(declared)) or 'it declares none'})"
            )


def check_suite(suite: dict[str, Any], ref: str, doc: dict[str, Any], problems: list[str]) -> None:
    """A schema-valid conversation suite `suite`, read from `ref`, against the assistant `doc` that names
    it (ADR 0140): it evaluates the assistant's agent, its case names are unique, and every tool an
    assertion or a scripted result names is a `need__operation` of the assistant, a tool its launches give
    the agent (ADR 0158): the `launch__<name>` of each launch, and `launch_status` once it declares one, a
    tool the platform offers to every conversation (`PLATFORM_TOOLS`), or a document tool (`ARTIFACT_TOOLS`,
    which the platform offers to the house assistant only, ADR 0295 §5; so are `SKILL_TOOLS`), or the
    proposal of an application (`APPLICATION_TOOL`, offered where the installation names a starter, ADR 0309
    §8). An assistant that declares tasks is offered `run_task` (`TASK_TOOL`). An assistant that declares no
    tool reaches the connectors an administrator opens to Ask as `<connector>__<operation>` (ADR 0277): a case
    may name one it scripts the answers of in its own `tool_results`, a fake of that connector (ADR
    0334, S102-07)."""
    if suite["agent"] != doc["agent"]:
        problems.append(
            f"{ref}:agent: the suite evaluates `{suite['agent']}`, the agent of assistant "
            f"`{doc['metadata']['name']}` is `{doc['agent']}`"
        )
    known = {f"{tool['need']}__{op}" for tool in _mappings(doc.get("tools")) for op in tool["operations"]}
    launches = {f"launch__{launch['name']}" for launch in _mappings(doc.get("launches"))}
    known |= launches | ({"launch_status"} if launches else set()) | PLATFORM_TOOLS | ARTIFACT_TOOLS
    known |= SKILL_TOOLS
    known.add(APPLICATION_TOOL)
    if _mappings(doc.get("tasks")):
        known.add(TASK_TOOL)
    seen: set[str] = set()
    for index, case in enumerate(suite["cases"]):
        if case["name"] in seen:
            problems.append(f"{ref}:cases/{index}/name: case `{case['name']}` is declared twice")
        seen.add(case["name"])
        problems.extend(
            f"{ref}:cases/{index}/{where}: not a JSON Schema: {why}" for where, why in shape_problems(case)
        )
        scripted = set(case.get("tool_results") or {}) if not _mappings(doc.get("tools")) else set()
        for where, tool in tools_named(case):
            if tool not in known and not (tool in scripted and _CONNECTOR_TOOL.fullmatch(tool)):
                problems.append(
                    f"{ref}:cases/{index}/{where}: `{tool}` is not a `need__operation` of the "
                    "assistant's tools nor the tool of one of its launches nor one the platform offers"
                )

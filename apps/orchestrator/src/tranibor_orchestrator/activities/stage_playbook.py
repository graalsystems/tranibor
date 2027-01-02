# SPDX-License-Identifier: Apache-2.0
"""The text of a stage's playbook: the work item's variables rendered into the agent's instructions.

Helpers of `stage`, which re-exports them; none of them is a Temporal activity.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from hashlib import sha256
from typing import Any

from tranibor_contracts import ContextPack, FindingTypeOffer
from tranibor_core import outside

from .plan import StagePlan
from .stage_tools import production_indicator_sources


def _render_playbook_text(
    plan: StagePlan,
    bundle: Any,
    item: Any,
    context: ContextPack,
    agent: Any = None,
    assistant: Any = None,
    finding_types: Sequence[FindingTypeOffer] = (),
    settings: Mapping[str, Any] | None = None,
) -> str:
    """`finding_types`: the run's, when its workflow declares some (ADR 0217): the output contract names
    them, an agent's own instructions included (the frame is the platform's). `settings`: what is set for the
    project, in a section of its own, as data (S112-75); none leaves the text as it was."""
    from tranibor_playbooks import frame, invariants_in, output_contract, render_playbook

    documents = item.documents or {}
    outside_item = outside.item_is_outside(item)
    # A name a stranger chose, for a template that reads it on its own (S112-06).
    reporter = getattr(item, "reporter", None) or ""
    if outside_item:
        reporter = outside.as_data(reporter)
    variables = {
        # `fields`: what the work item was born with (ADR 0031) — a child opened by a fan-out holds
        # there what its parent measured for it (ADR 0057, S38-15).
        "ticket": {
            "key": item.tracker_key,
            "title": outside.title_for_a_model(item),
            # The body opens with who filed it (#1179): every agent reads it where it reads the
            # request, an installed one included, without a new version of its instructions (whose
            # checksum holds the context block they were installed with).
            "body": _body_with_its_reporter(item),
            "fields": dict(item.fields or {}),
            "reporter": reporter,
        },
        # An earlier step's output reaches the prompt through the step's declared inputs (ADR 0077 §4, #909),
        # as `/internal/runs/{id}/ticket` serves it: a step that declares neither reads neither.
        "spec": _prompt_document(plan, documents, "spec_markdown"),
        "plan_markdown": _prompt_document(plan, documents, "plan_markdown"),
        # The inputs the transition declares (`inputs: [profils]`), read under their name: this is
        # how a trade step receives what the previous one produced.
        "inputs": {name: documents.get(name, "") for name in (plan.inputs or [])},
        "allowed_paths": list(item.allowed_paths or []),
        "context": context,
        "project": bundle.config,
        "production_indicators": production_indicator_sources(bundle.config, agent),
    }
    # The language a person reads the output in is the agent's author's to choose (ADR 0126); a
    # built-in role, which no author wrote, writes in English.
    language = getattr(agent.spec, "language", None) if agent is not None else None
    if agent is not None and agent.spec.instructions.strip():
        from jinja2 import TemplateError
        from temporalio.exceptions import ApplicationError
        from tranibor_core.instructions import render_instructions, render_task_instructions

        # Rendered in the sandbox, then framed: the output contract is not the author's. A
        # template that does not render (a sandbox-refused escape included) is not retried: it
        # will not render any better the fifth time.
        try:
            if assistant is not None:
                rendered = render_task_instructions(
                    agent.spec.instructions,
                    config=assistant["config"],
                    preferences=assistant["preferences"],
                    **variables,
                )
            else:
                rendered = render_instructions(agent.spec.instructions, **variables)
            return frame(rendered + _settings_section(settings), language, finding_types)
        except TemplateError as error:
            who = f"{agent.agent.slug}@{agent.version}"
            raise ApplicationError(
                f"the instructions of the agent `{who}` do not render: {error}",
                type="InvalidInstructions",
                non_retryable=True,
            ) from error
    # A registry agent without instructions runs its role's playbook, in its own language.
    text = render_playbook(
        plan.playbook or plan.role,
        **variables,
        invariants=invariants_in(language),
        output_contract=output_contract(finding_types),
    )
    return text + _settings_section(settings)


def _settings_section(settings: Mapping[str, Any] | None) -> str:
    """What is set for the project, fenced as what comes from outside is (S112-06): a partner or a customer
    typed it. Empty without any."""
    if not settings:
        return ""
    said = json.dumps(dict(settings), ensure_ascii=False, indent=2)
    return f"\n\n## Settings of this project\n\n{outside.as_data(said)}\n"


def _prompt_document(plan: StagePlan, documents: dict[str, Any], name: str) -> Any:
    """The spec or the plan as the step's prompt shows it: empty when the step does not declare it, unless
    its work item's interpreter started before the rule (`plan.documents_declared` false)."""
    # A stand-in plan (an eval's, a test's) that does not say is a plan from before the rule.
    if getattr(plan, "documents_declared", False) and name not in (plan.inputs or []):
        return ""
    return documents.get(name, "")


def _body_with_its_reporter(item: Any) -> str:
    """The work item's body as an agent reads it: `Filed by: <reporter>` first when it is known, the whole
    fenced as data when the item came from outside (S112-06): its reporter's name too."""
    body = item.body_snapshot or ""
    # A stand-in work item (an eval's, a dry run's) may not carry the column.
    reporter = getattr(item, "reporter", None)
    if reporter:
        body = f"Filed by: {reporter}\n\n{body}" if body else f"Filed by: {reporter}"
    return outside.as_data(body) if outside.item_is_outside(item) else body


def _playbook_ref(plan: StagePlan, agent: Any, prompt: str) -> str:
    """`agent:<slug>@<version>` (or the playbook, or the role) pinned by the prompt's digest."""
    digest = sha256(prompt.encode()).hexdigest()[:12]
    source = (
        f"agent:{agent.agent.slug}@{agent.version}" if agent is not None else (plan.playbook or plan.role)
    )
    return f"{source}@sha256:{digest}"

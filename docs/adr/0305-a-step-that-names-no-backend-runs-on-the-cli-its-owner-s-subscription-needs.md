# 0305 — A step that names no backend runs on the CLI its work owner's subscription needs

- **Status**: accepted, 2026-12-16 (the product owner's decision of 2026-12-16, stream S89; amends
  [ADR 0303](0303-a-person-chooses-where-the-subscription-they-lent-serves.md) §2, quoted under "Amended, and how")
- **Concerns**: `tranibor_orchestrator.activities.stage_placement`, `tranibor_core.placement`
  (`vendor_cli_not_used`); the `placement.decided` line of a run; the pages *Agents and models* and
  *Administration, Platform*

## Context

A person lends their Claude subscription to the platform and chooses where it serves (ADR 0303). It can be used
through the vendor's own CLI only, `claude-code` (ADR 0264 §5). The backend of a step is what the step names, else
what its agent names, else the project's `agent.default_backend`.

On 2026-12-16 a person had lent their account for all their runs, in an organisation that lets it serve every
project, and took charge of a work item. Its runs stayed on the organisation's gateway, at the work item's cost: the
project's default was `opencode`, which no subscription serves. The run's `placement.decided` line named no
subscription at all, because placement looks for a lent account only when the backend is a vendor's CLI. The person
saw a choice they had made be ignored, with no reason given anywhere.

## Decision

1. **A default yields to the person's choice; a named backend does not.** When neither the step nor its agent names
   a backend, and the project's default is no vendor's CLI, the platform asks placement where the run would go on
   each vendor's CLI. If the answer is the work owner's own subscription, the step runs on that CLI. All of placement's rules
   answer as they do for any run: the organisation's switch, the projects the person chose, the part of the plan they
   keep, the masking a ceiling requires, the deny lists, a model the vendor serves, a review the policy wants from
   another backend.
2. **The project and the platform keep the last word.** The CLI must be one the project allows
   (`agent.allowed_backends`; an empty list restricts nothing) and one the platform administrator enabled. A project
   that wants its default and nothing else allows it alone.
3. **The run says which of the two happened.** On the CLI, its `why` says the step named no backend and which
   default it left. Kept off it, its `why` holds `vendor_cli_not_used` with the setting that keeps it off, or
   placement's own reason (`lent_not_for_this_project`, `lent_reserved`...). A person who lent nothing is told
   nothing: their runs are placed, and described, as before.
4. **The agents that fix their own runtime are not concerned**: `code`, `prompt`, `hosted` and remote agents.

## Amended, and how

- **ADR 0303 §2**, where the person's choice decides the credential of a run on a vendor's CLI: it now also decides
  the backend of a step that names none. Nothing changes in who may lend, to whom it serves, or what stops it.

## Consequences

- **The same step may run on two CLIs.** Its person at their limit, with "continue on the organisation's model", sees
  the next run on the project's default. Each run starts its own session, so none is carried over from one CLI to the
  other.
- **A project on an empty list changes behaviour** for the people who lent an account: their steps move to
  `claude-code`. That is what they asked for; a project that refuses it lists its backends.
- **It holds for a person's own runner too**, when the policy prefers or requires one: a project whose default no
  runner can take was refused, or stayed on the platform, for that reason alone.
- **The budget of a work item still stops it first.** A replay on a spent budget asks for a top-up (ADR 0047) even
  when the next run would cost the organisation nothing.

## Alternatives rejected

- *Only write the reason in the journal*: true, and the person would still have to change a project's setting for
  everyone to have their own account used.
- *Override a named backend too*: a workflow or an agent that names one may depend on it (its skills, its
  instructions, its evaluations).
- *Make `claude-code` every project's default*: the default is the organisation's choice, and runs of people who lent
  nothing have no reason to move.

## Tests

`apps/orchestrator/tests/test_lent_subscription_cli.py`, named in the row of S89-95 in `docs/plan/status/S89.md`.

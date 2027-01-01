# 0384 — A model may be enabled for some projects only, and a member may ask for one

- **Status**: proposed, 2026-12-25 (plan
  [PLAN-2026-12-25-models-per-project-and-access-requests](../plan/PLAN-2026-12-25-models-per-project-and-access-requests.md),
  stream S106, stories S106-40 to S106-44); accepted when the owner merges it
- **Concerns**: `packages/contracts/openapi.yaml`, `db/models/gateway.py` (`model_catalogue_grants`,
  `model_requests`), `services/model_grants.py`, `services/model_catalogue.py`, `routers/model_catalogue.py`, a new
  `routers/model_requests.py`, `packages/core/src/tranibor_core/models.py` (the model policy) and its callers, the
  console's Models and Library pages; amends
  [ADR 0060](0060-a-gateway-agnostic-model-catalogue.md) (what `enabled` alone decides); keeps
  [ADR 0351](0351-data-classes-bound-the-model-a-run-may-use.md) unchanged

## Context

`model_catalogue.enabled` is one boolean per organisation: a model is usable by every project or by none. Every
member may already read the whole catalogue (`GET /orgs/{org}/models`), but the Library lists only the usable
models, so a member never sees a model they could ask for, and a member who wants one writes to an administrator
outside the product. An outbound host is already asked for and decided in the product
(`POST /orgs/{org}/egress/requests`), with its administrators told through the personal notices (ADR 0364).

## Decision

1. **Seeing is not using.** The Library shows every entry of the catalogue with one state for the context asked:
   `usable`, `on_request`, `refused_by_data`, `unavailable`. Its default filter is `usable`: the whole catalogue is
   one filter away, never the first screen.
2. **A grant is to a project.** `enabled` keeps its meaning (usable by the whole organisation). A table
   `model_catalogue_grants` holds (entry, project): an entry that is not enabled is usable in the projects it is
   granted to, and nowhere else. No grant to a person: the project already carries the budget and the data class.
   A context with no project (a conversation outside any project) sees only the enabled entries. A member's space
   (ADR 0348) is never a project to anyone: it is granted nothing and named in no grant.
3. **One rule, one place.** `admits(entry, project)` is `entry.enabled or project in entry.grants`. It is evaluated
   wherever `enabled` is read for a run: the model policy of `tranibor_core.models` and its callers (the run key,
   agent sessions, code sessions, conversation models, usable models). A tier (the `platform/*` profiles, the
   organisation's tiers) may only point at an enabled entry: a grant never makes a model a default.
4. **A grant never passes the data policy.** The data-class check runs after `admits` and is not changed. In
   `enforce` mode a request for a model the project's data forbids is refused when it is made (409, with the
   sentence of `data_classes.refusal`), and no administrator is disturbed. In `report` and `off` modes the request
   is taken and carries `data_warning`, the same sentence.
5. **A request is small.** `model_requests` holds the entry, the project, who asks, a reason (required, 500
   characters), a status (`pending`, `approved`, `refused`, `withdrawn`), who decided, when, and the decision's
   reason. One pending request per entry and project: asking again answers with the one waiting. At most 20 pending
   per person (429), as for hosts. An administrator approves **for the project** (writes a grant) or **for the
   organisation** (sets `enabled`), or refuses with a reason. The asker may withdraw. Everything is audited
   (`model.request.created`, `approved`, `refused`, `withdrawn`; `model.grant.added`, `removed`); the reason is in
   the audit line, never a key.
6. **Who.** Asking: a member of the project (the right that lets them start a run there). Deciding and editing
   grants: `model:catalogue:manage`. Reading one's own requests: the asker; reading all:
   `model:catalogue:manage`.
7. **What cannot be asked for.** An entry that could not run even if granted (`unavailable`: provider disabled or
   in error, no price, missing since) is not requestable; the state says why.
8. **Nothing changes at upgrade.** No grant and no request exist; every entry behaves as before.

S106-40 writes the contract, the two tables and the service that writes grants. The routes of the requests are
declared and not served (S106-42), and `include=all` and `granted_projects` are refused with a 422 until S106-41.

## Discussions

A discussion about a team project (`scope_kind` `project`, ADR 0230) uses the models granted to that project, for
a person who holds in it the right that lets them start a run there (the right of §6; reading the project is not
enough). The list of models, the choice and the check before each turn read it again, so a grant removed, a subject
changed or a right lost refuses the next turn. Every other discussion sees the enabled entries only, and a member's
space is never a project for this rule.

It is the subject that names the project, not the assistant: an installed assistant belongs to the organisation and
to no project (ADR 0133), and the discussion itself is held in its person's space (ADR 0348), which is granted
nothing. The class of a discussion about a project is at least that project's floor (ADR 0351), whoever asks.

A version's own model that only the grant admits is checked before each turn of such a discussion, like a chosen one.

Limits, stated:

- A discussion about a work item gets no grant, and the floor of the work item's project does not count.
- Opening a discussion is judged by the enabled entries: a version that names a model granted to the project and
  not enabled opens no discussion.
- A turn on the person's own runner reads neither the catalogue nor the data class, as before.
- The spend is booked on the person's space, with the project as the line's subject (ADR 0348 §11): the project's
  daily budget neither bounds it nor counts it.

## Opening a model takes a person

Amendment of 2027-01-01. An API token may not approve a request (ADR 0154 §7), yet an administrator's token could
enable the same model or grant it: an agent that holds one gave itself what a person was asked to agree to.

1. **Opening is refused to a token** (403, `decision_requires_session`): enabling an entry, granting it to a project
   it is not granted to, adding an enabled entry, going from `curated` to `open`, and deleting a disabled entry (with
   no entry, `open` mode admits the model).
2. **Closing is not**: disabling, removing a grant, going to `curated`. Nor is sending again the state already held.
3. **A deployment may allow it** (`TRANIBOR_TOKENS_MAY_OPEN_MODELS=true`, chart `tranibor-api.tokensMayOpenModels`),
   for one that sets its catalogue with a script. Unlike the legacy decision routes, this setting has no end date.
   It opens no request: approving one stays a person's.

Limit, stated: what bounds a model beside its opening (price, roles, usages, attested facts, the data policy, its
provider) is still written by an administrator's token.

## Alternatives rejected

- **A grant to a person.** A run is paid by its project and bounded by its project's data class; a grant to a
  person would follow them into every project they are in, past both.
- **Visibility as a setting** (an organisation chooses whether members see the catalogue). Every member reads it
  today; a setting would hide what a request needs to be written from, and add a mode to explain.
- **A request as a workflow decision** (a work item, a gate). It needs a project workflow to exist and to be
  routed, for a question only the organisation's administrator answers; the host requests are the precedent.

## Consequences

- An organisation can keep a model off and open it to the one project that needs it, and a member can ask where
  they can read the answer.
- Every caller that reads `enabled` for a run has to pass the project (S106-41); a caller that forgets it sees
  only the enabled entries, which refuses rather than admits.
- Limits, stated: no spending cap per grant (the project's budget and the entry's `max_usd_per_minute` remain the
  bounds), no grant to a person, no expiry date on a grant, no "recommended" mark.
- Limit, stated: removing a grant does not stop a run that already has its key. `mint_run_key` reads the grants
  before a run's first key; the key of a run still in the queue (`renew_queued_run_key`) is minted without reading
  them again, as when an entry is disabled. The run keeps its model to its end; stopping it is what cuts the model
  off at once. A run resumed after a person's answer is judged again (`resume_run`: the wait may last days): refused,
  its sandbox is destroyed, the stage replays, and that refusal sends the work item to a person.

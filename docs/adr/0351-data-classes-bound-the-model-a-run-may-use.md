# 0351 — Data classes bound the model a run may use

- **Status**: proposed, 2026-12-21, by the product owner's request of that day (plan
  [PLAN-2026-12-21-models-and-data-classes](../plan/PLAN-2026-12-21-models-and-data-classes.md), stream S106,
  decisions D5 and D6, story S106-00)
- **Concerns**: a new `tranibor_core.data_classes` (the scale, the rule grammar, the one decision function),
  `Organization.settings["data_policy"]`, `org_connectors`, `connector_operations`, `knowledge_bases` and a project's
  configuration (a data class each), `plugin-server.schema.json` (a server's and an operation's `data_class`), the
  places that already call `model_refusal` (`apps/orchestrator/…/activities/run_key.py`, `services/agent_sessions.py`,
  `services/code_sessions.py`, `services/conversation_models.py`), the usable-models list, a report route and the
  console's Library, Models and project pages; builds on
  [ADR 0350](0350-a-declared-provider-can-be-served-through-the-deployment-s-gateway.md) (the facts of a model),
  [ADR 0083](0083-web-search-is-a-governed-tool-whose-backend-declares-what-it-keeps.md) and
  [ADR 0324](0324-a-search-provider-in-the-mcp-catalogue-declares-what-it-keeps-and-the-ceiling-bounds-its-install.md)
  (`data_handling`, a bound, "an unknown value fails every bound that reads it"),
  [ADR 0257](0257-permissions-are-rules-a-person-can-read.md)
  (permission rules and `model_refusal`),
  [ADR 0097](0097-a-run-reads-a-restricted-base-on-behalf-of-its-initiator.md) and
  [ADR 0114](0114-what-a-run-writes-after-reading-a-restricted-base-stays-restricted.md) (restricted knowledge) and
  [ADR 0253](0253-an-operation-s-access-and-effects-are-the-organisation-s-to-classify-a-server-only-suggests.md)
  (a server declares or hints, the organisation classifies)

## Context

Once an organisation can enable models from several providers (ADR 0350), "which model may see which data" becomes
a question the platform must answer, not a warning a person is expected to read. Checked on `main` at `2f5491425`:

- **The platform already refuses a model by a rule.** `model_refusal` (ADR 0257) is called where a model is chosen
  for a run, a session or a conversation: `activities/run_key.py` (`mint_run_key`), `services/agent_sessions.py`,
  `services/code_sessions.py` and three times in `services/conversation_models.py`. A second check beside each is a
  small change.
- **The platform already bounds a provider by what it keeps.** A search backend and a catalogue server declare
  `data_handling`, a ceiling bounds it, and an unknown value fails the bound (ADRs 0083 and 0324). A model has no such
  declaration until ADR 0350.
- **Data already has a restricted state.** A restricted knowledge base is served to a run on behalf of the person
  who started it, and what the run writes after reading it stays restricted (ADRs 0097 and 0114). It is the one
  sensitivity the platform tracks, and it is a flag on a work item, not a bound on a model.
- **Connectors carry no sensitivity.** A connector has an access (`read` or `write`) and effects (ADR 0253), and
  nothing says that one reads payroll and another reads a public calendar.
- **The model cannot change in the middle of a run.** A run with a command-line engine has its model fixed at
  start; what it reads afterwards cannot move it to another model.
- **Some uses of a model are not an agent's.** Embedding, deciding between options, distilling, routing and
  evaluating also send content to a model, through platform profiles, with no agent to ask what it can reach.
- **What a person types is not known in advance.** No source declares it.

## Decision

1. **A fixed scale: `public < internal < secret`.** Three classes, in that order, the same in every organisation. A
   scale an organisation can change would make rules and reports mean different things from one deployment to
   another.

2. **Four kinds of sources carry a class.**
   - A **connector** has a class, and each of its operations may have one (an operation more sensitive than its
     server says so).
   - A **knowledge base** has a class, and a `restricted` base is at least `secret` (ADRs 0097 and 0114).
   - A **project** has a class that is a floor: nothing in it runs below.
   - **Web search** is `public`.
   Anything not declared has the organisation's **default class**, `internal` unless set otherwise.

3. **Who classifies.** The value an administrator sets wins, in either direction; the console warns when it goes
   below what the source declared. Under it, a plugin's server descriptor **declares** the class of its server and its
   operations; a remote MCP server may **hint** with `_meta["tranibor/data-class"]` on the server or a tool. A hint is
   kept as a suggestion beside the effective value and never decides (ADR 0253's reasoning: the server's word is the
   server's). The owner of the data classifies, which is why the organisation's value prevails. A project's owner may
   raise their project's floor and never lower it below the organisation's.

4. **The class of a run is static, and is a maximum.** The class of an (agent, project) is the highest class among
   the project's floor, the connectors and operations the agent **can** call, and the knowledge bases it **can** read
   (what `GET /agents/{slug}/access` already resolves), not among what it has read. The model cannot change during a
   run, so a rule that waited for what was read would come too late. The check names **the source that raised the
   class**, so the refusal and the report say which connector to change or which model to pick. A conversation's class
   is the maximum of the default class and what its assistant can reach, recomputed at each turn.

5. **What a person types is not classified.** Neither the text a person types nor an attachment is. Hence the
   default class: every discussion is at least `internal`. The personal-data floor of the guard (ADR 0257 §7) remains
   the net for what a person pastes.

6. **A rule per class is a list of alternatives, each a conjunction of conditions on facts.** A model may be used
   for a class when **at least one** alternative of that class is satisfied. An alternative has these optional keys:
   `tag`, `vendor`, `provider`, `model` (a glob on the name), `max_retention_days`, `training_use: false`,
   `assurance` (a list of `contract`, `declared`), `hosting` (a list of `on_premise`, `vendor`, `aggregator`) and
   `region` (a list). `{}` is satisfied by every model. There is **no comparison of versions**. An alternative
   that reads a fact the entry does not state (`null`) is **not satisfied**: an unknown fact satisfies no condition,
   which is the vocabulary of ADR 0324. An empty list, an unknown key or an invalid glob is refused when the rules
   are written.
   The rules are written by an organisation administrator, in sentences the console generates from the same
   structure (one generator, as the permission rules have).

7. **The core's default rules.** They state only what the facts can prove:

   | Class | Alternatives |
   |:--|:--|
   | `public` | `{}` (any enabled model) |
   | `internal` | `{max_retention_days: 0}` or `{hosting: [on_premise]}` |
   | `secret` | `{max_retention_days: 0, assurance: [contract]}` or `{hosting: [on_premise]}` |

   An organisation replaces them to add what it has reviewed and contracted (a vendor it signed with, a tag it puts
   on its own models). A rule names the vendor's facts, never a model name, so a new model of that vendor is
   admitted only when its entry carries the facts.

8. **Modes: `off`, `report`, `enforce`.** `off` is the default for **every existing organisation**: nothing changes
   when the platform is upgraded. `report` computes the check and records the event
   `tranibor.security.data_class_checked` with `would_refuse`, without refusing. `enforce` refuses before any key is
   minted, with a sentence naming the source that raised the class and the guarantee the model lacks. A change of
   mode and of rules is audited.

9. **One computation, called beside every `model_refusal`.** The call sites in the Context call it, and the model
   selectors (the project's, the agent builder's, Ask's) show a model **greyed with the reason**; the usable-models
   list says, for each model, which classes it may serve and, with a project and an agent, whether it is allowed.

10. **Uses that are not an agent's are reported and not refused in this stream.** `embed`, `decide`, `distill`,
    `route` and `eval` appear in the report with the class of what they read, the model and the verdict, and are never
    refused here: refusing them would stop the platform's own functions before the organisation has seen the report. The
    organisation decides, with the report in hand, before it turns `enforce` on.

11. **No behaviour is added by this ADR.** The contract (S106-02), the pure module (S106-10), the classes on
    sources (S106-11), the policy (S106-12), the check (S106-13), the usable list (S106-14), the report (S106-15) and
    the console (S106-16 to S106-20) follow.

## Alternatives rejected

- **Rules on model names and version comparators** (for example "this vendor, version at least 5.1"). A name
  pattern admits a future model nobody reviewed, and it matches the same vendor's model served through an
  aggregator, which is another contract. A rule on facts fails a model whose entry lacks the guarantee, with no
  version to compare.
- **Dynamic tainting** (the class rises as the run reads). With command-line engines the model cannot change in
  the middle of a run, so the check would come after the data has gone.
- **A warning per tool shown to the person instead of a refusal.** A warning is not a control: the person who
  would heed it is not the one who connected the tool, and an agent started by a schedule has no one to read it.
- **A scale per organisation.** Rules, reports and the plugins' declarations would not mean the same thing twice.
- **The server decides its class.** It is the server's word (ADR 0253); the owner of the data classifies.

## Consequences

- An organisation that does nothing sees no change (`off`). One that moves to `report` learns which projects and
  which platform uses already break the rules it would write, before anything is refused.
- Some platform uses (embedding, deciding) may run on a model that does not satisfy a rule the organisation
  wants for `internal`; the report shows it, and the choice between changing the model and accepting it is the
  organisation's, before `enforce`.
- A default class for connectors that declare nothing means a new connector is `internal` until someone says
  otherwise; plugins' descriptors (S106-22) and remote servers' hints (S106-24) reduce what stays undeclared.
- Limits, stated:
  - the classification is **static**: an agent that can reach `secret` data needs a `secret` model even for a
    harmless task;
  - typed text and attachments are not classified, and the personal-data floor is the only net for them;
  - a free model has no per-run request cap, so a provider's rate limit fails the step;
  - the availability of a model is not shown;
  - an organisation-level provider and the direct mode are not wired (ADR 0350);
  - `report` and `enforce` bind the models of agents, sessions and conversations, not the platform's own
    profiles.

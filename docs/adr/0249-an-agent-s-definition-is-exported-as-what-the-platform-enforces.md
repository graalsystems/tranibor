# 0249 — An agent's definition is exported as what the platform enforces: a document, a sheet, a computed autonomy level

- **Status**: accepted, 2026-12-01 (merged in #2537), proposed 2026-11-29 by the product owner's request of that day (plan
  [PLAN-2026-11-29-agent-definition-and-approvals](../plan/PLAN-2026-11-29-agent-definition-and-approvals.md),
  stream S90)
- **Concerns**: a new route `GET /orgs/{org}/agents/{slug}/export`, a new contract
  `packages/contracts/schemas/agent-export.schema.json` (through a `contract-change` PR), the function
  behind `GET /orgs/{org}/agents/{slug}/access` (`AgentAccess`, `tranibor_api.schemas.agents`), the CLI
  (`tranibor agent export`), the console's agent page, `openapi.yaml`; builds on
  [ADR 0127](0127-an-agent-is-a-closed-set.md) (what a version reaches in a project, with its origin),
  [ADR 0128](0128-a-tool-grant-may-bind-its-arguments.md),
  [ADR 0101](0101-governance-the-platform-does-not-enforce-is-refused.md) and
  [ADR 0250](0250-an-operation-s-approval-may-depend-on-its-arguments.md)

## Context

People who answer for an agent — its project owner, a security reviewer, an auditor, a customer's
procurement, an AI Act register — ask the same question: *what can this agent do, and who stops it?* Today
the answer is spread over the agent version (`AgentSpec`: instructions, model, tools, knowledge, memories,
network, limits, budget, evals, release policy), the organisation's operation rules
(`connector_operations`: policy, approver group, argument constraints), the project's narrowings, the
plugin's floors, and the console's access tab. `GET /orgs/{org}/agents/{slug}/access` (ADR 0127 §6) already
resolves one version in one project, with the origin of each component, by the same function as the run's
own tool listing; it is a JSON answer for the console, not a document a person keeps or sends.

Several specifications describe agents (surveyed on 2026-11-29):

| Specification | What it says | Why it is not our format |
|:--|:--|:--|
| Agent Manifest v1.0 (agent-manifest-spec.org) | identity, owner, purpose, `forbidden_actions`, autonomy level 0-3, `stopping_authority` | every field is declared by the author and checked by nobody; one author, no adoption |
| AgenTrust Agent Manifest v0.2 | a signed record of hashes: prompt, policy bundle, tool catalogue, model, approvals | hashes only, nothing a person reads; CoSAI WS4 closed its RFC #149 "not planned" on 2026-10-15 |
| Oracle Open Agent Specification | prompt, model, tools, flows, `requires_confirmation` | portable behaviour, but no approvers, budgets, network or rights |
| A2A Agent Card, AGNTCY OASF | identity, skills, authentication, signature | a catalogue entry: no prompt, tools or approvals |

None carries what the platform enforces: who approves which call, under which condition, within which
budget and network. Exporting into one of them alone would drop exactly that, or restate it as
declarations, which ADR 0101 refuses.

## Decision

1. **One document, `kind: AgentExport`, computed, never written.**
   `GET /orgs/{org}/agents/{slug}/export?version=&project=&format=json|yaml|markdown` answers a document
   (`apiVersion: tranibor/v1`, validated by `agent-export.schema.json`) built from the stored version and, with
   `project`, from **the function `/access` and the run's tool listing already share**. The export cannot
   say an agent may do what a run would not be offered, nor omit what it would. Without `project`, the
   document says what the version declares and marks every component that depends on a project
   `unresolved`.

2. **What it holds**, each item with its **origin** (`agent`, `project`, `organisation`, `plugin`,
   `frame`, as ADR 0127 names them):
   - **identity**: slug, display name, version, the version's digest, scope (ADR 0061), its **responsible
     person** and who may **stop** it (S90-13, under [ADR 0252](0252-every-agent-has-a-responsible-person-kept-true-when-people-leave.md)), provenance
     (`plugin:<plugin>/<slug>@<v>` with the plugin's content digest and source, ADR 0093; or a fork's
     upstream), the export's own time and the platform's version;
   - **purpose**: the description, and the **instructions in full** (a person cannot judge an agent whose
     prompt they cannot read; whoever may read the version may read them);
   - **model**: requested, resolved in the project, and where the resolution came from;
   - **what it can do**: every tool offered, by source (connector, catalogue, extension, web, frame), with
     its access (`read`, `write`), its effective policy (`allowed`, `approval`, `conditional`), who approves
     (`approver_group`, rank, `min`, separation of duties, step-up), its argument constraints per level
     (ADR 0128) and its approval conditions per level (ADR 0250);
   - **what it cannot do**: every operation of every connector the agent reaches that it **will not be
     offered**, with the reason — forbidden by the organisation or the project, not named by the version,
     undeclared by the plugin's server, closed by a schema drift — and the web, catalogue and extension
     tools its project opens that its version does not name. This replaces a declared `forbidden_tools`
     list: everything is closed by default (ADR 0034, ADR 0127), so a declared list would restate the
     default and could disagree with it; the computed list cannot;
   - **what it reads and remembers**: knowledge bases, skills (with versions), memories and their modes,
     the workspace (`none`, `read`, `write`), the network (hosts, rate);
   - **bounds**: limits (turns, minutes), budgets (run, day, month) and what happens at each, the runtime
     and its isolation;
   - **how it reaches production**: the release policy and its gates, and the eval suite (case names,
     which are live);
   - **autonomy** (point 3).

3. **An autonomy level is computed, never declared.** The export summarises the table of point 2 on the
   four-level scale readers already know (Agent Manifest v1.0 §8), as the platform measures it in one
   project:
   - **0, advisory**: no tool that writes is offered (whatever its policy) and the workspace is not
     `write`;
   - **1, supervised**: every write offered needs a person for every call (`approval`);
   - **2, bounded**: at least one write is offered `allowed` or `conditional`, within the version's grants
     and constraints;
   - **3, self-initiated**: never computed today. A run of the platform is always started by a workflow, a
     trigger, a schedule or a person, never by the agent; the export says so and lists the triggers and
     schedules of the project's workflows that name the agent.
   A tool whose effect the platform does not know (a catalogue `mcp:` tool, an extension without
   `x-tranibor-access`) counts as a write. The level is a summary for a reader; the table is the truth,
   and the level is computed by one function with a test per level.

4. **Three faces of one document.** `json` and `yaml` are the document; `markdown` is a sheet rendered
   from it by the same code (sections in the order of point 2, a table per tool source, the instructions
   in a fenced block), which the console offers as a download and prints. `tranibor agent export <slug>
   [--project] [--version] [--format]` calls the route. A PDF is the browser's print of the sheet.

5. **Rights and audit.** The export answers what `/access` answers to the same caller (a project agent to
   that project's members, a personal agent to its owner and an `org_admin`, 404 otherwise, ADR 0061), and
   is recorded `agent.export` with the version, the project and the format.

6. **Other formats are converters, decided one at a time.** A converter to Oracle Agent Spec, an OASF
   record or an A2A card may follow when a customer asks; each says, in its output, what it could not carry
   (`x-tranibor-dropped`), and each is its own decision. None is written now.

## Consequences

- A project owner sends one file to the security reviewer instead of screenshots of three admin pages.
- "What can it not do" becomes a list a reader can check, without a second source of truth.
- The access function gains what ADR 0128 §5 left out (a tool's constraints) and ADR 0250's conditions;
  the console's access tab and the export show the same thing.
- The export changes as the organisation's rules change: two exports of one version on two days may
  differ. Each carries its time, the version's digest and the platform's version, so a reader knows what it
  describes; it is not signed (below).

## Alternatives rejected

- **Adopting Agent Manifest v1.0 or AgenTrust as the export.** The first is declarations nobody checks; the
  second is hashes nobody reads. Both drop who approves what.
- **A declared `forbidden_tools` (or `forbidden_actions`) list in `AgentSpec`.** Redundant with closed by
  default, and it would be a second place to keep in agreement with the operation rules.
- **A declared autonomy level.** The platform knows the answer; asking the author would invite a wrong one
  (ADR 0101).
- **Signing the export now** (a JWS over the canonical JSON, as A2A cards are signed). Useful once a third
  party must verify an export it received; until then the version's digest and the plugin's signature say
  what was published. Reconsidered with the first converter.

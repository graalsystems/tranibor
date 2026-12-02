# 0260 — An agent is imported from a repository or an upload, pinned, previewed, and gated by what it brings

- **Status**: proposed, 2026-12-02 (asked by the product owner on 2026-12-01: "a developer imports an agent by
  uploading or pointing at a repository"; decision D9 of
  [PLAN-2026-12-02-agents-at-work](../plan/PLAN-2026-12-02-agents-at-work.md), stream S91)
- **Concerns**: new routes `POST /orgs/{org}/agent-imports` (a repository URL and a reference, or an upload),
  `GET /orgs/{org}/agent-imports/{id}` and `POST /orgs/{org}/agent-imports/{id}/apply`; the CLI
  (`tranibor agent import`); the New agent page of the console; `apps/api` (a new `services/agent_imports.py`
  beside `skill_import_git`), `packages/contracts` (a `contract-change` PR); builds on
  [ADR 0050](0050-skill-supply-chain-gate.md) (a git import pins a commit; the gate),
  [ADR 0062](0062-remote-agents-over-a2a.md) (a remote agent by its card),
  [ADR 0080](0080-hosted-prompt-and-voice-agents.md) (a hosted agent from an image or a zip built at
  publication), [ADR 0093](0093-an-agent-ships-as-a-plugin.md) (plugins, the second approval),
  [ADR 0231](0231-a-source-the-operator-trusts-lets-one-administrator-install-its-plugins-that-bring-a-server.md)
  (one administrator for a trusted source's listed plugins), [ADR 0245](0245-an-administrator-declares-a-forge-account-by-its-login.md)
  (forge accounts) and [ADR 0249](0249-an-agent-s-definition-is-exported-as-what-the-platform-enforces.md)
  (`AgentExport`)

## Context

A developer who has an agent in a repository, or in a file on a laptop, has no way to bring it in. The New
agent page drafts one from a sentence or lets a person fill the builder; hosted agents take an image or a
zip (ADR 0080); a remote agent takes a card URL (ADR 0062); a plugin carries agents but is installed from an
operator's source (ADR 0093). Only **skills** import from a repository (ADR 0050: a commit, github.com and
gitlab.com over HTTPS, a preview, the gate). There is no `tranibor agent` command that imports, and ADR 0249
made the agent's definition exportable as a document without a way back in.

Five things can sit in a repository, and they do not carry the same risk:

| Shape | What it is | What it can do on its own |
|:--|:--|:--|
| a declarative agent | an `AgentExport`-shaped YAML or JSON (`agents/*.yaml`): instructions, model, the tools it names, knowledge, limits | nothing: text read by the platform; every tool still goes through the organisation's rules and the project's grants |
| a plugin | `plugin.yaml` with its agents, skills, connectors and possibly a server (ADR 0093) | a server runs code with secrets once configured (ADR 0096) |
| an A2A card | a remote agent's card (ADR 0062) | nothing here: the agent runs elsewhere, behind the organisation's egress rules |
| a hosted agent's sources | code for an image the platform builds (ADR 0080) | runs code in the run's pod |
| skills | `SKILL.md` folders (ADR 0050) | are read by agents; a `high` skill carries a script or a URL |

## Decision

1. **Two doors, one pipeline.** A person gives either a repository URL with a reference, or an upload (a
   file, or a zip) with the same content. The API **pins**: a branch or a tag is resolved to a 40-hex commit
   (ADR 0050 §1), an upload to its SHA-256. Everything after works on the pinned bytes only.
2. **Only the import rules of ADR 0050 for the transport**: github.com and gitlab.com, HTTPS, a tarball, no
   credentials in the URL, a timeout, no redirect, a size cap on the archive and on what is read, a link, a
   device or a non-UTF-8 text file refuses the file that holds it. The network sits behind a fetcher with a
   recorded fake (ADR 0005). A **private repository** is read with the requesting member's linked forge
   account (ADR 0161, ADR 0245), never with a token typed into the import; a member without a linked account
   gets a 422 that says so.
3. **Detection, then a preview that writes nothing.** The pinned tree is scanned for the five shapes
   above (`agents/*.yaml`, `plugin.yaml`, an A2A card at its well-known path or named in the import,
   a hosted source with its manifest, `SKILL.md` folders). The preview lists what will be created, each
   item with its **gate** (point 5), its findings, and what it brings that the organisation has not seen:
   tools not connected here, a model the organisation does not offer, a skill. Nothing is stored but the
   import record (URL, commit, the preview's digest, the requester).
4. **The shape of a declarative agent is `AgentExport`.** The document ADR 0249 produces is the document the
   importer reads, as the natural way back: `kind: AgentExport`, `apiVersion: tranibor/v1`, the same schema.
   Only the **declared** parts are read (identity, instructions, model, the tools named, knowledge, memories,
   limits, budgets, release gates, evals). The **computed** parts (what it cannot do, the autonomy level, the
   origins) are ignored on import and recomputed afterwards: a file cannot declare a level or a grant it has
   not earned. A tool the document names that the organisation does not offer stays closed, and the preview
   says so (everything is closed by default, ADR 0034, ADR 0127).
5. **The gate depends on what is brought, not on who asks.**
   - **A declarative agent, an A2A card, skills rated `low` or `medium`: one administrator's word.** The
     import is applied by one person who may manage agents (`agent:manage`); **no second administrator is
     needed**, because the import creates a draft version and gives it no power the organisation's rules do
     not already give (tools are granted per project, ADR 0127; releases pass the version's own gates,
     ADR 0071; an A2A agent's egress is the organisation's).
   - **A skill rated `high`, a plugin with a server, a hosted agent's code: the second person of
     ADR 0050 and ADR 0093 §4**, unchanged. Code is **built by the platform** at publication, as a hosted zip
     is (ADR 0080 §9), never at import and never at run start. The two-administrator gate applies to a
     **server or a high-risk skill**, not to a declarative import.
   - **ADR 0231 option A is not this door.** It lets one administrator install the plugins an operator's
     source names, signed OCI releases only. A plugin or a server imported from a git repository is not a
     release of a source: it keeps the second person, whoever's repository it is, and `approval.single` does
     not reach it. A git release is not waived (ADR 0231, decision 1).
6. **An import declared on the fly is not an operator's source.** The URL given to an import is a one-off
   act by a person, recorded with its commit; it does not add the repository to the operator's `sources`
   and it does not make its later versions trusted. A repository the organisation imports from often is
   added by the operator to the values, where it gets a signature policy, or by an administrator to the
   organisation's skill sources (ADR 0050 §4) for skills.
7. **Apply is refused if the ground moved.** `POST …/{id}/apply` re-reads the pinned commit (or the stored
   upload), recomputes the preview's digest and refuses (409) if it differs: a force-moved reference, a
   deleted repository or an edited upload cannot slip a different content past the person who looked. A
   person applies **what they previewed**.
8. **Provenance and audit.** An imported version records its source (`git:<url>@<commit>#<path>` or
   `upload:<sha256>`), its preview's digest and the importer; ADR 0249's export shows it as provenance. The
   audit writes `agent.import.preview` and `agent.import.apply` (URL, commit, shapes found, gates applied,
   the importer) and, for what waits for a second person, the existing approval entries.
9. **Rights.** Previewing and applying a declarative import need `agent:manage` in the organisation (or the
   project, for a project agent); importing skills keeps `skill:import` (ADR 0050 §4). An API token may
   preview; applying needs a person session when the import creates an agent (ADR 0154 §7).

## Consequences

- A developer imports an agent with `tranibor agent import <url> [--ref]` or from the console, sees what it
  would create and what it needs, and applies it alone when it is only a definition.
- The two-administrator gate stays where the risk is (code that runs, a server with secrets, a high-risk
  skill) and is not asked of a text file whose every tool is still granted by the organisation.
- ADR 0231's option A and this decision are two doors with two different guarantees: a signed catalogue
  release on the operator's list, versus a person's one-off import. A reader must not confuse them; each ADR
  says it.
- A forge's public API is read at import (rate limits, an outage): the preview says so and the import may be
  retried.

## Not decided here

- A converter from Oracle Agent Spec or an OASF record (ADR 0249 §6): its own decision when asked.
- Importing from a registry of agents (a catalogue the operator does not run).
- An update flow ("this agent has a newer commit"): the skills' `…/update` proposal (ADR 0050 §5) is the model;
  not before the first version of the import is used.

## Tests that would prove it (each fails without the change)

1. A fixture repository per shape (declarative agent, plugin, A2A card, hosted sources, skills): detected and
   previewed, with its gate; nothing but the import record is written.
2. A branch is resolved to its commit; a reference moved between preview and apply is refused (409).
3. A declarative import applies on one administrator's word with no `org_plugin_approvals` row; the same
   repository with a server, a hosted source or a `high` skill waits for a second person.
4. The computed parts of an `AgentExport` (autonomy, "cannot do", origins) are ignored; a tool the
   organisation does not offer stays closed and is named in the preview.
5. A private repository without a linked account is a 422; a URL with credentials, a non-allowlisted host and
   an oversize archive are refused.
6. A plugin imported from git is not waived by `approval.single` (ADR 0231), whatever its name.

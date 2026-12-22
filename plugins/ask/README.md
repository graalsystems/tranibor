# Ask

The house assistant of the core (ADR 0236). One assistant, bundled offline, that every member of an
organisation can ask about their work. It is plugin content like any other (ADR 0133): no code, no business
vocabulary.

| Part | Path | What it is |
|:--|:--|:--|
| Manifest | [`plugin.yaml`](plugin.yaml) | `ask` 0.3.16, core `>=0.30.1,<1.0.0` |
| Agent | [`agents/ask.yaml`](agents/ask.yaml) | a `prompt` agent: reads the platform as the person before it claims anything, cites numbered sources, says what it could not read, never claims a change, answers in the language of the question; answers of up to 32 000 tokens (`runtime.max_output_tokens`), room for a tool's script and its page |
| Assistant | [`assistants/ask.yaml`](assistants/ask.yaml) | surfaces console, MCP and embed; every knowledge base the person may read (`knowledge: [{reach: person}]`, ADR 0238); the `research` task (ADR 0239) and the `make` task (ADR 0309 §5); a budget of 5 $ per discussion and 50 $ per person and month (an installation lowers or raises either, `policy_overrides.budget`); conversations kept 90 days; a memory of facts about the person that the agent only proposes (ADR 0136) |
| Workflow | [`workflows/make.yaml`](workflows/make.yaml) | the `make` task: one job step in the job image `make` (`packages/make`), which runs the script the person confirmed on the discussion's files, with no network |
| Evals | [`evals/ask.yaml`](evals/ask.yaml), [`evals/ask-conversations.yaml`](evals/ask-conversations.yaml) | the instruction checks, and the conversation suite on fixture persons (ADR 0140) |

The web: the agent names `tools.web: [search, fetch]`; a discussion is offered them only under the organisation's
ceiling, and `web_fetch` reads only a link that a search of that discussion returned (ADR 0238).

The organisation's sources: the plugin declares none. The MCP servers an administrator opens to Ask reach every
discussion by a platform rule, each read as the person (ADR 0277); the agent's instructions say how to use them.

Documents: the platform offers this assistant `write_artifact` and `edit_artifact` (ADR 0295 §5). The first
writes Markdown as an artifact of the person, laid out as slides, a document or a sheet; the second replaces one
passage and makes the next version. A PowerPoint, Word or Excel file is an export of a version (ADR 0293's
renderer). Two other layouts run in the console: a page (one HTML file) and a diagram (Mermaid), in a frame that
reaches nothing (ADR 0301). The instructions say when to use them and what they cannot do.

Applications: when what the person asks for is software (ADR 0309 §8: several related tables, a write to another
system, readers outside the organisation, an uptime someone answers for), the platform offers `propose_application`
instead of a document, once the installation names a starter in its one setting, `application_starter` (a template
repository started from the design system; what it holds: `docs/deployment.md`, "Ask's applications: the starter").
The card says why; confirmed, a work item of a workflow that delivers code is filed in a project the person chose,
and the person keeps a link to the repository, not its code. The instructions say when not to: one table, a
checklist, a tool to enter hours, a dashboard, a report.

## The archive

The core ships this plugin as `plugins/offline/ask-<version>.tar.gz`, pinned in `plugins/offline/plugins.lock`.
After any change to this directory, bump the version in `plugin.yaml` if it is a release, then run
`make plugins-build`; `make plugins-check` (and CI) refuses an archive that is not this directory packed.

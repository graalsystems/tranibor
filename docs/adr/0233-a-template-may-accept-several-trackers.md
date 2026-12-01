# 0233 — A template may accept several trackers, in order of preference

- **Status**: accepted, 2026-11-30 (asked by the product owner on 2026-11-30, from finding #2422)
- **Concerns**: [ADR 0093](0093-an-agent-ships-as-a-plugin.md) (a plugin ships templates),
  [ADR 0096](0096-a-plugin-s-code-runs-as-an-mcp-server-the-platform-runs.md) (a plugin's server runs on
  Kubernetes), [ADR 0228](0228-servicenow-is-a-built-in-tracker.md) (ServiceNow is also a core tracker),
  `packages/contracts/schemas/template.schema.json` (`requires.connectors.tracker`),
  `packages/core/src/tranibor_core/plugins` (`template_trackers`), `apps/api/src/tranibor_api/services/
  plugin_tracker.py` (`wire_template_tracker`), `tools/gen_contracts.py`

## Context

A template names the tracker its projects use in `requires.connectors.tracker`: a core tracker type, or
`plugin:<plugin>/<server>`, a plugin's server that implements the tracker profile (S43-07). When it names a
plugin's server, a project made from it is wired to that server, and its creation is refused (422) while the
server does not run.

ADR 0228 gave the core its own ServiceNow tracker, usable on every install, because a plugin's server runs
only on Kubernetes (ADR 0096). The ServiceNow plugin's template `itsm-incident-triage` still names the
plugin's server, and the template format can name only one tracker: on Docker Compose or a laptop the
template cannot be used, even by an organisation that would take the core's ServiceNow tracker (#2422).

## Decision

1. **A list, in order of preference.** `requires.connectors.tracker` is one choice, as before, or a non-empty
   list of distinct choices, each a core tracker type or `plugin:<plugin>/<server>`. Only the tracker may be a
   list; every other connector kind stays one type. One choice and a list of that one choice mean the same.
2. **The first usable choice wins.** At creation a project made from the template gets the first choice the
   organisation can use. A plugin's server is usable when the plugin is installed, the server implements the
   tracker profile and runs (the existing `tracker_problem`); it is then wired as before. A core tracker type
   is always usable and wires nothing: the project's tracker is set like any other, with its settings and
   secrets (the new-project page's connector form, or `PUT /projects/{id}/connectors/tracker`). A plugin's
   server passed over is logged (`template_tracker_fallback`) with its reason.
3. **Refused only when no choice is usable**, with each choice's reason. A template whose choices are all
   core types behaves as before: nothing is wired.
4. **Checked when the plugin is validated.** Every `plugin:` choice of a plugin's template names that plugin
   and one of its servers that `implements: [tracker]`, as the single choice was.
5. **The generated TypeScript follows.** `tools/gen_contracts.py` reads `patternProperties`: a key that
   matches a pattern is typed in the object's index beside the additional keys
   (`[key: string]: string | Array<string>` for `requires.connectors`).

## Consequences

- The ServiceNow plugin may declare `tracker: [plugin:servicenow/servicenow, servicenow]`: its server where it
  runs, the core's tracker elsewhere. That change is the plugin's, in `tranibor-agents`, and needs a core that
  reads lists (the plugin's floor).
- The template still requires the organisation connector `servicenow: mcp` (the plugin's governed ITSM tools:
  similar incidents, CMDB, knowledge), which ADR 0228 did not port. A list of trackers does not make that
  template run without the plugin's server; a variant whose agent works from the tracker alone is the
  plugin's decision.
- A creation request cannot choose among the template's trackers: the order is the template's. A request
  that wants a core tracker over a running server sets the tracker after creation.
- A core that does not read lists refuses such a template at validation (the schema), so a plugin that uses a
  list raises its floor.

## Rejected alternatives

- **A separator inside one string** (`plugin:servicenow/servicenow|servicenow`). It keeps the type a string
  but hides a list in a convention every reader must parse; the schema could not check each choice.
- **A second key** (`requires.tracker_fallback`). Two places to read one decision, and only one fallback.
- **Letting every connector kind be a list.** No other kind has an alternative today; the tracker is the
  only one a plugin's server can stand for.

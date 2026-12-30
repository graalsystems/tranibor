# 0380 — An action sends what a step wrote

- **Status**: accepted, 2026-12-24, by the product owner (story S100-09)
- **Concerns**: `apps/api/src/tranibor_api/services/action_outputs.py`, `services/actions.py`
  (`propose_for_transition`), `packages/core/src/tranibor_core/dsl/action_outputs.py`, the workflow validator;
  extends ADR 0035 (governed actions), applies ADR 0114 (restricted knowledge)

## Context

A workflow's action was rendered with the work item's fields alone. A workflow could have an agent write a post
and a person review it, and then had no way to send that post: the action could only publish a text somebody had
typed in a field beforehand. On 2026-12-24 a publishing workflow (write, review, publish) was set up as a member;
its last step had to stay manual. The ways around were an agent that calls the connector itself, which moves the
write out of the approved action, or a person who copies the text.

## Decision

1. **`outputs.<name>` in `title`, `justification` and `params`.** The value is the one the next step would be
   given: the work item's document, so a person's edit after the run counts, or the content of the latest text
   file. An object can be read into; written whole, it is JSON.
2. **Effects keep reading `params` only.** What leaves is therefore in the action's stored parameters: the approver
   sees it, and an edit made after the proposal changes nothing that was approved.
3. **Approval rules do not read outputs.** Who approves stays decided by the fields and the workflow's text: an
   agent must not choose its own approver.
4. **Named, declared, and nothing else.** The names are read from the template's syntax tree. The validator refuses
   an output no step declares (`action.output_unknown`), a read that names none (`action.output_unnamed`) and one in
   an effect (`action.output_in_effect`). Only the named outputs are loaded.
5. **Refused, with the reason, rather than sent wrong**: no value; written before the work item came back
   (`recurred_at`); a file that is not a text (since [ADR 0397](0397-an-action-carries-a-file-by-its-digest.md), it
   is carried by its digest); more than 200,000 characters; a file that no longer matches its
   digest. The transition fails and its `on_fail` applies.
6. **A work item marked by restricted knowledge sends none** (ADR 0114): its outputs may carry the base's content,
   and an action's parameters are shown to approvers and leave the platform.

## Alternatives rejected

- **Copy an output into a field first.** Fields are inputs people type and forms validate; a step writing them would
  blur who said what.
- **Let effects read outputs.** The value would be read when the action runs, after the approval.
- **Warn instead of refusing a restricted work item.** Nobody checks a warning at the moment a text leaves.

## Consequences

- A connector's operation still decides whether a person approves (`policy`); reading an output lowers no guarantee.
- Parameters are rendered as text, as they were: an operation that needs a list takes its JSON.
- A value is stored a second time, in the action's parameters, and follows the action's retention.

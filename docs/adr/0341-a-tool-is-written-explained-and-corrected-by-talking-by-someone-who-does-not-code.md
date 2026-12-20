# 0341 — A tool is written, explained and corrected by talking, by someone who does not code

- **Status**: proposed, 2026-12-20 (product owner's request of the same day: "a person who does not code must be
  autonomous: generate the tool with the house assistant, test it, ask *this calculation does not look right,
  explain*, then *fix the tool*")
- **Concerns**: a recipe and its revisions (ADR 0334 §6, `recipe_proposals`, S102-07), a recipe's run and its page
  (S102-08, `AutomationRunDetail`), the make job and its tool bridge (ADR 0334 §1-2, `tranibor_make`,
  `tool_scripts`), the house assistant's tools (`conversation_toolset`), the automation's page (S102-06) and an
  offered tool's approval (ADR 0338 §1); builds on [ADR 0334](0334-a-person-s-automation-is-a-recipe-that-reads-through-their-connectors-and-proposes-its-writes-as-one-batch.md)
  and [ADR 0338](0338-a-tool-is-offered-to-a-group-reads-under-its-owner-s-delegation-on-its-schedule-and-a-schedule-is-a-sentence.md)

## Context

A tool (ADR 0334) is a script the house assistant writes from a discussion, confirmed by the person, run without a
model. Its figures are computed, never typed. That holds for whoever wrote the script. The person who asks for it,
though, often does not read Python, and the loop they need is a conversation:

1. "Make me the tool." The assistant writes it (S102-07): this works.
2. "This figure does not look right, explain it." The assistant cannot: after a run that succeeded it receives
   the document the run made, and the script's own output only when the run failed (`AutomationRunDetail.output`).
   It would explain from the script it remembers, which is the guess the tool exists to avoid.
3. "Fix it." The assistant proposes the whole script again (S102-07's revision): every line can change, the
   person cannot see which did, and a 25 kB script is written again for a one-line change.
4. "Show me it is right now." Nothing shows the person the figures before and after on the same data: a new run
   reads the sources again, which have moved since.
5. Weeks later, from the tool's page, the person cannot go back to the discussion that wrote it: the link exists
   in the list of kept artifacts only.

An administrator approving an offered tool (ADR 0338 §1) has the same problem as the person: they read a script.

## Decision

1. **A run keeps its trace, and the assistant reads it.** A recipe's run keeps, beside its outputs and with their
   access: the result of each tool call it made (the data the tool returned, masked as the run's journal masks,
   capped per call and per run, the cap said when reached), the lines its script printed whether it succeeded or
   failed, and `out/figures.json` when the script writes one: the named figures it computed, each with the
   inputs it was computed from. The house assistant gets a read tool on the runs of the person's own automations
   (`read_run_trace`: a run, optionally one call or one figure). Its instructions: a recipe writes
   `figures.json` for every figure its document shows, and an explanation quotes the trace, never the script's
   intent. The trace is kept as long as the run's outputs.

2. **A revision is an edit.** The assistant revises a recipe by edits (`script_edits`: an ordered list of
   `{old, new}`, each `old` found exactly once, applied by the platform to the latest revision's script), as
   `edit_artifact` revises a document. The whole script is proposed again only when most of it changes. The
   card the person confirms shows what changed as the platform computed it (a diff), and the assistant's
   sentence of what it changes in the calculation. The digest is that of the edited script.

3. **A correction is proven on the same data.** Before a revision is kept, the person may run it on the trace of
   a previous run: the make job's tool bridge answers each call from that run's recorded results (same
   operation and arguments; a call the trace does not hold is refused and the run says which), so nothing is read
   again and nothing is written. The run's page and the discussion show its `figures.json` beside the previous
   run's: each figure, before, after, and the difference. A replay's outputs are marked as a replay and never
   become the tool's current version, are never shared and never scheduled.

4. **The tool's page leads back to its discussion.** The automation's page has "Discuss this tool": it opens the
   discussion that wrote its current revision (for a copy taken from an offer, ADR 0338 §1, the copy's own
   discussion). A revision made there is the next version of the same tool.
   As built (S102-19): a make writes the head of its name in its own discussion, so the discussion a tool names
   (`origin`) is the one that wrote its current revision. When it was erased or is no longer the owner's, the page
   offers a new discussion (`POST /artifacts/{id}/discussion`): the tool moves there (ADR 0295 §2 as amended),
   seeded with its recipe, and a make there that writes the same file is its next version.

5. **An approval reads what the person read.** An offer's approval card (ADR 0338 §1) carries, beside the
   script, the assistant's sentence for each revision since the last approved one, the diff, and the figures of
   the last replay, when there is one.

## Consequences

- A person who does not code asks, reads the figures, asks why, and asks for a fix; they judge the fix on figures
  they can read. The model writes code only for what changes.
- A run's trace holds what the sources returned: it is the person's data, kept with the run's outputs, under the
  same access and retention, and counted in the person's storage.
- Revising a tool costs tokens for the change, not for the script.

## Alternatives

- **Let the assistant read the script and explain.** It explains what it meant, not what ran. Rejected.
- **A new run to check a fix.** The sources moved since; a difference proves nothing. Kept as the last step, not
  as the proof.
- **Write tools from files only (an API or CLI that takes a script).** Useful to a developer, of no use to the
  people this ADR is for. Not decided here.

## Delivery

Four stories in stream S102: the trace and its read tool (point 1), revisions as edits (point 2), the replay and
its comparison (point 3), and the way back to the discussion with the approval card (points 4 and 5).

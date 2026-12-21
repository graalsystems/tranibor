// SPDX-License-Identifier: Apache-2.0
/**
 * A work item's handoff, as the editor shows it (ADR 0344 §8, ADR 0155): what `GET /work-items/{id}/handoff`
 * serves, written as one Markdown page, and the command line that opens a code session on the item. The
 * editor starts nothing itself: `tranibor code --item` does the session, in a terminal of the editor.
 */
import type { WorkItemHandoff } from "@tranibor/contracts/api";

/** A tracker key (`FON-123`) or an id: letters, digits, `.`, `_`, `-`; never a character a shell reads. */
const REFERENCE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/;

export function isWorkItemReference(value: string): boolean {
  return REFERENCE.test(value);
}

/** The command the terminal runs; the reference is checked first, so nothing a shell would read gets there. */
export function localCommand(reference: string): string {
  if (!isWorkItemReference(reference))
    throw new RangeError(`\`${reference}\` is not a work item's key or id`);
  return `tranibor code --item ${reference}`;
}

/** A fence longer than any run of backticks in `text`, so the text cannot close it. */
function fence(text: string): string {
  const longest = Math.max(0, ...(text.match(/`+/g) ?? []).map((run) => run.length));
  return "`".repeat(Math.max(3, longest + 1));
}

function block(text: string): string {
  const mark = fence(text);
  return `${mark}text\n${text}\n${mark}`;
}

/** The handoff as Markdown: the state, then what a person needs to take the item over, section by section. */
export function handoffMarkdown(handoff: WorkItemHandoff): string {
  const lines: string[] = [`# ${handoff.key ?? handoff.work_item_id} — ${handoff.title}`, ""];
  lines.push(`State: **${handoff.state_display}**${handoff.paused ? " (paused)" : ""}`);
  if (handoff.held_by) {
    lines.push(
      `Held by a code session of ${handoff.held_by.user_display ?? "someone"} since ${handoff.held_by.since}.`,
    );
  }
  if (handoff.workspace) {
    const w = handoff.workspace;
    lines.push(
      `Workspace: ${w.url} — base \`${w.base_ref}\`${w.work_ref ? `, work branch \`${w.work_ref}\`` : ""}${w.head ? ` at \`${w.head}\`` : ""}`,
    );
  }
  if (handoff.last_run) {
    const r = handoff.last_run;
    lines.push(`Last run: ${r.stage ?? "—"} — ${r.status}${r.ended_at ? ` (${r.ended_at})` : ""}`);
  }
  if (handoff.pending_question) {
    const q = handoff.pending_question;
    lines.push("", `## Waiting for a person (${q.kind})`, "", q.text);
  }
  if (handoff.specification) lines.push("", "## Specification", "", handoff.specification);
  if (handoff.recap) {
    const r = handoff.recap;
    lines.push("", `## What the last run did (${r.stage})`, "");
    if (r.withheld) lines.push("_The project's policy keeps this recap from you._");
    else lines.push(r.text + (r.truncated ? "\n\n_(cut)_" : ""));
  }
  if (handoff.refused_gates.length > 0) {
    lines.push("", "## Gates that refused it", "");
    for (const gate of handoff.refused_gates) {
      lines.push(`- **${gate.name}**: ${gate.detail}`);
      for (const note of gate.annotations) lines.push(`  - ${note}`);
    }
  }
  if (handoff.check_log && handoff.check_log.lines.length > 0) {
    const log = handoff.check_log;
    lines.push(
      "",
      `## Check log${log.ref ? ` (${log.ref})` : ""}${log.truncated ? ", the end of it" : ""}`,
      "",
    );
    lines.push(block(log.lines.join("\n")));
  }
  const fields = Object.entries(handoff.fields);
  if (fields.length > 0) {
    lines.push("", "## Fields", "");
    for (const [name, value] of fields) lines.push(`- \`${name}\`: ${JSON.stringify(value)}`);
  }
  lines.push("", "---", "To work on it here: **Tranibor: Work on this work item locally**.");
  return lines.join("\n") + "\n";
}

// SPDX-License-Identifier: Apache-2.0
/** The demo's `@` and `/` (ADR 0362): a few objects of each kind and a skill of each owner. */
import type { MentionChoice, MentionChoices, MentionKind, MentionQuery, UsableSkill, UsableSkillQuery, UsableSkills } from "@tranibor/contracts/api";

type Entry = MentionChoice & { within?: string };

const of = (kind: MentionKind, ref: string, title: string, more: Partial<Entry> = {}): Entry => ({ kind, ref, title, ...more });

const inside = { project: "billing", within: "project:billing" };

const CHOICES: Entry[] = [
  of("project", "billing", "Acme billing", { detail: "billing", opens: true }),
  of("project", "people", "Acme people", { detail: "people", opens: true }),
  of("project", "billing-2025", "Acme billing 2025", { detail: "billing-2025", codes: ["archived"], opens: true }),
  of("work_item", "w-acme-12", "ACME-12 Export the ledger", { detail: "Open", ...inside, opens: true }),
  of("work_item", "w-acme-13", "ACME-13 Check the credit notes", { detail: "Review", ...inside }),
  of("run", "r-acme-12", "ACME-12 second attempt", { detail: "Export the ledger", codes: ["failed"], ...inside }),
  of("workflow", "billing/delivery", "delivery", inside),
  of("artifact", "art-acme", "Acme month-end report", { layout: "document" }),
  of("knowledge_base", "handbook", "Acme handbook", { opens: true }),
  of("document", "doc-leave", "Leave policy", { within: "knowledge_base:handbook" }),
  of("agent", "acme-reviewer", "Acme reviewer"),
  of("assistant", "coach", "Acme coach"),
  of("skill", "sk-release-notes", "release-notes", { detail: "Writes release notes" }),
  of("connector", "acme-jira", "acme-jira", { detail: "tracker" }),
  of("member", "u-ada", "Ada Acme", { detail: "ada@acme.test" }),
  of("group", "g-finance", "Acme finance"),
  of("discussion", "c-credit-notes", "Credit notes migration plan", inside),
  of("automation", "schedule:a1", "Weekly ledger check", inside),
  of("decision", "d1", "Approve the ledger export", { codes: ["approval"], ...inside }),
  of("finding", "f1", "Missing test on the export", { codes: ["high", "pending"], ...inside }),
  of("plugin", "coaching", "coaching"),
  of("file", "billing:src/export.py", "src/export.py", { within: "project:billing", project: "billing" }),
];

const KINDS = [...new Set(CHOICES.map((c) => c.kind))];

const archived = (c: Entry) => c.codes?.includes("archived") ?? false;

/** As the server: an archived project answers its name alone, and last; names holding the words, those beginning with them first; files only inside a project, asked for. */
export function mockMentionables({ q = "", kind, within, project, limit = 5 }: MentionQuery): MentionChoices {
  const words = q.toLowerCase();
  const here = CHOICES.filter((c) => (within ? c.within === within : true));
  const kinds = KINDS.filter((k) => (k !== "file" || within?.startsWith("project:")) && here.some((c) => c.kind === k));
  const groups = kinds.flatMap((k) => {
    if (kind ? k !== kind : k === "file") return [];
    const rank = (c: Entry) => (archived(c) ? 4 : 0) + (c.title.toLowerCase().startsWith(words) ? 0 : 2) + (c.project === project ? 0 : 1);
    const found = here.filter((c) => c.kind === k && c.title.toLowerCase().includes(words) && (words || !archived(c))).sort((a, b) => rank(a) - rank(b));
    const items = found.slice(0, limit).map((c) => ({ ...c, within: undefined }));
    return items.length ? [{ kind: k, items, more: found.length > limit }] : [];
  });
  return { q, groups, kinds };
}

const SKILLS: UsableSkill[] = [
  { id: "sk-my-summary", name: "weekly-summary", description: "Summarises my week", scope: "personal", version: 2 },
  { id: "sk-release-notes", name: "release-notes", description: "Writes the release notes of billing", scope: "project", project: "billing", version: 3 },
  { id: "sk-tone", name: "house-tone", description: "Writes in the house's tone", scope: "org", version: 1 },
];

export function mockUsableSkills({ q = "" }: UsableSkillQuery): UsableSkills {
  const found = SKILLS.filter((s) => `${s.name} ${s.description}`.toLowerCase().includes(q.toLowerCase()));
  return { groups: (["personal", "project", "org"] as const).flatMap((scope) => (found.some((s) => s.scope === scope) ? [{ scope, items: found.filter((s) => s.scope === scope) }] : [])) };
}

// SPDX-License-Identifier: Apache-2.0
/**
 * "Try it in Ask": the start box of `/ask` opens holding `/name `, through what it keeps for the tab
 * (`lib/unsent.ts`), with the skill among the box's mentions so that it goes by its id (ADR 0362 §5).
 * Another owner's skill of that name leaves the mentions: `/name` stands for one. What was already typed there stays, after the name.
 */
import type { Mention } from "./mentions";
import { keepUnsent, unsent } from "./unsent";

export function prepareAsk(org: string, skill: { id: string; name: string }): void {
  const box = `start.ask:${org}`;
  const token = `/${skill.name} `;
  const typed = unsent(box);
  if (!typed.startsWith(token)) keepUnsent(box, token + typed);
  let kept: Mention[] = [];
  try {
    kept = JSON.parse(unsent(`${box}~mentions`) || "[]") as Mention[];
  } catch {
    kept = [];
  }
  const mention: Mention = { kind: "skill", ref: skill.id, title: skill.name };
  keepUnsent(`${box}~mentions`, JSON.stringify([...kept.filter((m) => m.kind !== "skill" || m.title !== skill.name), mention]));
}

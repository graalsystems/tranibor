// SPDX-License-Identifier: Apache-2.0
/** A `SKILL.md` written by the three fields of the editor, and read back into them (ADR 0362 §12). */
import { parseSkillMd } from "./skill-contents";

/** The server's rule for a skill's name (`services/skills.py`, `NAME`). */
export const SKILL_NAME = /^[a-z][a-z0-9-]{1,62}$/;

export interface SkillDraft {
  name: string;
  when: string;
  body: string;
  /** The front matter lines the fields do not hold (`license: …`), written back as they were. */
  rest: string[];
}

export const EMPTY_DRAFT: SkillDraft = { name: "", when: "", body: "", rest: [] };

export function composeSkillMd({ name, when, body, rest }: SkillDraft): string {
  // A JSON string is a valid double-quoted YAML scalar.
  const head = [`name: ${name}`, `description: ${JSON.stringify(when.trim())}`, ...rest];
  return `---\n${head.join("\n")}\n---\n\n${body.trim()}\n`;
}

export function readSkillMd(text: string): SkillDraft {
  const { meta, body } = parseSkillMd(text);
  const value = new Map(meta);
  const lines = text.replace(/\r\n/g, "\n").split("\n");
  const end = lines.findIndex((line, index) => index > 0 && line.trim() === "---");
  const rest: string[] = [];
  let held = false;
  for (const line of lines[0]?.trim() === "---" && end > 0 ? lines.slice(1, end) : []) {
    const key = /^([A-Za-z_][\w-]*):/.exec(line)?.[1];
    // An indented line belongs to the key above it.
    if (key) held = key !== "name" && key !== "description";
    if (held) rest.push(line);
  }
  return { name: value.get("name") ?? "", when: value.get("description") ?? "", body: body.trimEnd(), rest };
}

// SPDX-License-Identifier: Apache-2.0
/** The skills `/` offers (ADR 0362 §11): the person's, their projects' and the organisation's. */
import type { UsableSkill, UsableSkillQuery, UsableSkills } from "@tranibor/contracts/api";
import { request } from "./api";

export type { UsableSkill, UsableSkills };

/** `POST /orgs/{org}/usable-skills` (the words in the body, never in the address); a group is absent when empty. */
export function listUsableSkills(org: string, { q = "", project }: UsableSkillQuery = {}, signal?: AbortSignal): Promise<UsableSkills> {
  const query: UsableSkillQuery = { q, project, limit: 50 };
  return request<UsableSkills>(`/orgs/${encodeURIComponent(org)}/usable-skills`, { method: "POST", body: JSON.stringify(query), signal });
}

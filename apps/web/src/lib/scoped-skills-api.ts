// SPDX-License-Identifier: Apache-2.0
/**
 * The skills of a person and of a project, their sharing and the organisation's two switches (ADR 0362,
 * tag `skills-of-ask`). The organisation's own library is `api.skillsPage` and its neighbours.
 */
import type {
  AskSkillSettings,
  AskSkillSwitches,
  ScopedSkill,
  ScopedSkillCreate,
  ScopedSkillPage,
  ScopedSkillScope,
  SkillFiles,
  SkillShareAsk,
  SkillShareDecision,
  SkillShareRequest,
  SkillShareRequestPage,
  SkillVersion,
} from "@tranibor/contracts/api";
import { request } from "./api";

export interface Owner {
  scope: ScopedSkillScope;
  project?: string | null;
}

function query(params: Record<string, string | number | null | undefined>): string {
  const search = new URLSearchParams();
  for (const [name, value] of Object.entries(params))
    if (value !== null && value !== undefined && value !== "") search.set(name, String(value));
  return search.size ? `?${search.toString()}` : "";
}

const one = (id: string) => encodeURIComponent(id);
const json = (method: string, body: unknown): RequestInit => ({ method, body: JSON.stringify(body) });

/** The active skills, or the archived ones: the API lists one or the other. */
export const listScopedSkills = (org: string, owner: Owner, archived: boolean, cursor?: string) =>
  request<ScopedSkillPage>(
    `/orgs/${org}/scoped-skills${query({ scope: owner.scope, project: owner.project, archived: archived ? "true" : undefined, limit: 100, cursor })}`,
  );
export const createScopedSkill = (org: string, body: ScopedSkillCreate) =>
  request<ScopedSkill>(`/orgs/${org}/scoped-skills`, json("POST", body));
/** With `skill`, the archive is refused unless it is the next version of that one. */
export const importScopedSkill = (org: string, owner: Owner, archive: Blob, skill?: string) =>
  request<ScopedSkill>(`/orgs/${org}/scoped-skills/import${query({ scope: owner.scope, project: owner.project, skill })}`, {
    method: "POST",
    body: archive,
    headers: { "Content-Type": "application/zip" },
  });
export const getScopedSkill = (org: string, id: string) => request<ScopedSkill>(`/orgs/${org}/scoped-skills/${one(id)}`);
export const updateScopedSkill = (org: string, id: string, status: "active" | "archived") =>
  request<ScopedSkill>(`/orgs/${org}/scoped-skills/${one(id)}`, json("PATCH", { status }));
export const deleteScopedSkill = (org: string, id: string) =>
  request<void>(`/orgs/${org}/scoped-skills/${one(id)}`, { method: "DELETE" });
export const publishScopedSkillVersion = (org: string, id: string, body: SkillFiles) =>
  request<SkillVersion>(`/orgs/${org}/scoped-skills/${one(id)}/versions`, json("POST", body));
export const getScopedSkillVersion = (org: string, id: string, version: number) =>
  request<SkillVersion>(`/orgs/${org}/scoped-skills/${one(id)}/versions/${version}`);
export const shareScopedSkill = (org: string, id: string, body: SkillShareAsk) =>
  request<SkillShareRequest>(`/orgs/${org}/scoped-skills/${one(id)}/share`, json("POST", body));
export const listSkillShareRequests = (org: string, cursor?: string) =>
  request<SkillShareRequestPage>(`/orgs/${org}/skill-share-requests${query({ limit: 100, cursor })}`);
export const getSkillShareRequest = (org: string, id: string) =>
  request<SkillShareRequest>(`/orgs/${org}/skill-share-requests/${one(id)}`);
export const decideSkillShareRequest = (org: string, id: string, body: SkillShareDecision) =>
  request<SkillShareRequest>(`/orgs/${org}/skill-share-requests/${one(id)}`, json("PATCH", body));
export const getAskSkillSettings = (org: string) => request<AskSkillSettings>(`/orgs/${org}/ask-skills`);
export const putAskSkillSettings = (org: string, body: AskSkillSwitches) =>
  request<AskSkillSettings>(`/orgs/${org}/ask-skills`, json("PUT", body));

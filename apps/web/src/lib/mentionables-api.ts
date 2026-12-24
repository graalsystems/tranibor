// SPDX-License-Identifier: Apache-2.0
/** What `@` offers in the box of a discussion (ADR 0362 §8 and §9): the objects the person may name. */
import type { MentionChoice, MentionChoices, MentionKind, MentionQuery } from "@tranibor/contracts/api";
import { request } from "./api";

export type { MentionChoice, MentionChoices, MentionKind, MentionQuery };

/**
 * `POST /orgs/{org}/mentionables`, in the server's order. A read sent as a POST: what a person types stays out
 * of the address, which an ingress logs.
 */
export function listMentionables(org: string, query: MentionQuery, signal?: AbortSignal): Promise<MentionChoices> {
  return request<MentionChoices>(`/orgs/${encodeURIComponent(org)}/mentionables`, { method: "POST", body: JSON.stringify(query), signal });
}

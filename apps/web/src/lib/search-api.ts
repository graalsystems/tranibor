// SPDX-License-Identifier: Apache-2.0
/**
 * The console's search (OR-1204-23, ADR 0266): one request for every kind the organisation lists, each read by
 * the API under the rule of its own list route, and where each item found opens. Asking the assistant from the
 * search opens a new discussion whose page sends the question as its first turn, never in a URL.
 */
import type { Conversation, SearchHit, SearchKind, SearchResults } from "@tranibor/contracts/api";
import { request } from "./api";
import { openDiscussion } from "./ask-api";
import { handOver } from "./ask-handoff";
import type { Focus } from "./ask-focus";
import { orgConnectorHref } from "./connector-link";

export type { SearchHit, SearchKind, SearchResults };

/**
 * `POST /orgs/{org}/search`: the kinds the caller may read that match, each cut to `limit`. What is typed goes in
 * the body, never in the address: the box searches while the person types, a question for the assistant included,
 * and a proxy or an ingress logs the query string of every request.
 */
export function searchOrganisation(org: string, q: string, limit = 5, signal?: AbortSignal): Promise<SearchResults> {
  return request<SearchResults>(`/orgs/${encodeURIComponent(org)}/search`, {
    method: "POST",
    body: JSON.stringify({ q, limit }),
    signal,
  });
}

const enc = encodeURIComponent;

/** The page an item found opens: the same page its list opens. */
export function hitHref(hit: SearchHit, org: string): string {
  switch (hit.kind) {
    case "project":
      return `/p/${enc(hit.key)}`;
    case "work_item":
      return `/p/${enc(hit.project ?? "")}/items/${enc(hit.key)}`;
    case "artifact":
      // The same page for its owner and for a reader (S95-07): the server decides what each sees there.
      return `/artifacts/${enc(hit.key)}`;
    case "workflow":
      return `/p/${enc(hit.project ?? "")}/workflows/${enc(hit.key)}`;
    case "agent":
      return `/agents/${enc(hit.key)}`;
    case "assistant":
      return `/assistants/${enc(org)}/${enc(hit.key)}`;
    case "skill":
      return `/skills/${enc(hit.key)}`;
    case "knowledge_base":
      return `/knowledge/${enc(hit.key)}`;
    case "connector":
      return orgConnectorHref(hit.key);
    case "member":
      return `/admin/members/${enc(hit.key)}`;
  }
}

/**
 * "Ask the assistant": a NEW discussion about the page the search was opened on (`POST /me/conversations`
 * without `reuse`), its question handed to the discussion's page in memory (`lib/ask-handoff.ts`, as the Ask
 * home does), which sends it once as its first turn. The question never travels in a URL.
 */
export async function askInNewDiscussion(question: string, focus: Focus, org?: string): Promise<Conversation> {
  const opened = await openDiscussion(focus, { org });
  handOver(opened.id, { text: question, files: [] });
  return opened;
}

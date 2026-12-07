// SPDX-License-Identifier: Apache-2.0
/**
 * What the Ask panel asks the API (S63-56): to open (or resume) a discussion about a focus, and to list the
 * discussions about one. The question is never in a URL: a discussion is opened empty, the question is
 * then posted as a turn.
 */
import type { ConversationPage, Conversation } from "@tranibor/contracts/api";
import { request } from "./api";
import { aboutOf, listFilterOf, type Focus } from "./ask-focus";

/**
 * `POST /me/conversations`: with `reuse` the latest discussion about the same focus that was active in the
 * last 24 hours comes back (it has messages), else a new one is opened (it has none). With `model` (S63-92) the
 * new one opens with that model, and a model it may not be given is refused before anything is created.
 */
export function openDiscussion(focus: Focus, options: { org?: string; reuse?: boolean; model?: string } = {}): Promise<Conversation> {
  return request<Conversation>("/me/conversations", {
    method: "POST",
    body: JSON.stringify({
      ...(options.org ? { org: options.org } : {}),
      about: aboutOf(focus),
      ...(options.reuse ? { reuse: "latest_open" } : {}),
      ...(options.model ? { model: options.model } : {}),
    }),
  });
}

/** `GET /me/conversations?scope_kind&scope_ref`: the person's own discussions about a project or a ticket. */
export function discussionsAbout(focus: Focus, limit = 5): Promise<ConversationPage> {
  const filter = listFilterOf(focus);
  const query = new URLSearchParams();
  if (filter) {
    query.set("scope_kind", filter.scope_kind);
    query.set("scope_ref", filter.scope_ref);
  }
  query.set("limit", String(limit));
  return request<ConversationPage>(`/me/conversations?${query.toString()}`);
}

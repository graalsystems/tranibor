// SPDX-License-Identifier: Apache-2.0
/**
 * What a discussion is about, as the console knows it (S63-56, ADR 0230, ADR 0236). The focus is
 * derived from the route: a ticket page is about the ticket, a project page about the project,
 * anywhere else about everything. It is a focus, not a fence: the person's rights are the only limit.
 * Salvaged from `scopeOfPath` of #2456.
 */
import type { ConversationScope, ConversationSummary } from "@tranibor/contracts/api";
import { qualify } from "./api";

export type Focus =
  | { kind: "organisation" }
  | { kind: "project"; ref: string }
  | { kind: "work_item"; ref: string };

export const EVERYTHING: Focus = { kind: "organisation" };

/** The focus of the page a person is on: a ticket, a project, else everything. */
export function focusOfPath(pathname: string): Focus {
  const match = /^\/p\/([^/]+)(?:\/items\/([^/]+))?(?:\/|$)/.exec(pathname);
  if (!match) return EVERYTHING;
  const project = safeDecode(match[1] ?? "");
  if (match[2]) return { kind: "work_item", ref: safeDecode(match[2]) };
  return { kind: "project", ref: project };
}

/** The project a ticket page belongs to, for the focus choices; null elsewhere than a ticket page. */
export function projectOfTicketPath(pathname: string): string | null {
  const match = /^\/p\/([^/]+)\/items\/[^/]+(?:\/|$)/.exec(pathname);
  return match ? safeDecode(match[1] ?? "") : null;
}

function safeDecode(value: string): string {
  try {
    return decodeURIComponent(value);
  } catch {
    return value;
  }
}

export function focusKey(focus: Focus): string {
  return focus.kind === "organisation" ? "organisation" : `${focus.kind}:${focus.ref}`;
}

/** The body of `POST /me/conversations` for this focus. */
export function aboutOf(focus: Focus): ConversationScope {
  return focus.kind === "organisation" ? { kind: "organisation" } : { kind: focus.kind, ref: refOf(focus) };
}

/**
 * A project is named to the API as `org:slug`: a bare slug present in two of the person's organisations
 * is refused as ambiguous (404). A ticket key is already unique within its project's route.
 */
function refOf(focus: Exclude<Focus, { kind: "organisation" }>): string {
  return focus.kind === "project" ? qualify(focus.ref) : focus.ref;
}

/** The query of `GET /me/conversations` for the discussions about this focus. */
export function listFilterOf(focus: Focus): { scope_kind: "project" | "work_item"; scope_ref: string } | null {
  return focus.kind === "organisation" ? null : { scope_kind: focus.kind, scope_ref: refOf(focus) };
}

/** What a discussion says it is about, in the console's terms (its ref is an id, never a name). */
export function focusOfConversation(
  conversation: Pick<ConversationSummary, "scope_kind" | "scope_ref"> | undefined,
): Focus {
  const kind = conversation?.scope_kind ?? "organisation";
  if (kind === "organisation" || !conversation?.scope_ref) return EVERYTHING;
  return { kind, ref: conversation.scope_ref };
}

/** True when `conversation` is about `focus`, the focus naming its subject by id, slug or key (`aliases`). */
export function isAbout(
  conversation: Pick<ConversationSummary, "scope_kind" | "scope_ref"> | undefined,
  focus: Focus,
  aliases: readonly string[] = [],
): boolean {
  const kind = conversation?.scope_kind ?? "organisation";
  if (kind !== focus.kind) return false;
  if (focus.kind === "organisation") return true;
  const ref = conversation?.scope_ref;
  return !!ref && (ref === focus.ref || aliases.includes(ref));
}

// SPDX-License-Identifier: Apache-2.0
/** Reading what an assistant said: its citations, and the accounts it asks the person to connect. */

/** `[document title, version]`: how the platform asks the assistant to cite a knowledge passage. */
export interface Citation {
  title: string;
  version: string;
}

export function citationsOf(text: string): Citation[] {
  const found = new Map<string, Citation>();
  for (const match of text.matchAll(/\[([^\][\n]{1,120}?),\s*(?:v|version\s*)?(\d+)\]/gi)) {
    const citation = { title: (match[1] ?? "").trim(), version: match[2] ?? "" };
    found.set(`${citation.title}@${citation.version}`, citation);
  }
  return [...found.values()];
}

/** An account to connect first: the console page that starts the consent. */
export interface ConnectLink {
  connector: string;
  org: string;
  href: string;
}

/** The consent links an answer carries (`account_not_connected` hands the person the console's connect URL). */
export function connectLinksOf(text: string, extra: { connect_url?: string }[] = []): ConnectLink[] {
  const urls = [...text.matchAll(/\S*\/me\/connected-accounts\/[a-z0-9._-]+\/connect\?org=[A-Za-z0-9._-]+/g)].map(
    (m) => m[0],
  );
  for (const e of extra) if (e.connect_url) urls.push(e.connect_url);
  const links = new Map<string, ConnectLink>();
  for (const url of urls) {
    const match = /\/me\/connected-accounts\/([a-z0-9._-]+)\/connect\?org=([A-Za-z0-9._-]+)/.exec(url);
    if (!match) continue;
    const link = { connector: match[1] ?? "", org: match[2] ?? "", href: `/me/connected-accounts/${match[1]}/connect?org=${match[2]}` };
    links.set(link.href, link);
  }
  return [...links.values()];
}

/**
 * The account a confirmed write could not reach the source with (S63-121): the action stays `confirmed` without
 * `executed_at` and its stored answer is `account_not_connected` with the console's connect URL. `null` for any
 * other action.
 */
export function unsentForAccount(action: {
  status: string;
  executed_at?: string | null;
  result?: unknown;
}): ConnectLink | null {
  if (action.status !== "confirmed" || action.executed_at) return null;
  const body = (action.result as { body?: { type?: unknown; connect_url?: unknown } } | null | undefined)?.body;
  if (!body || body.type !== "account_not_connected") return null;
  const link = connectLinksOf("", [{ connect_url: typeof body.connect_url === "string" ? body.connect_url : undefined }])[0];
  return link ?? null;
}

/** A connector's name in words: `microsoft-365` is `Microsoft 365` (the server says the same in its step label). */
export function serviceName(connector: string): string {
  const words = connector.replace(/[-_.]+/g, " ").trim();
  return words ? words.replace(/\b\w/g, (c) => c.toUpperCase()) : connector;
}

/** The accounts to connect that a discussion's steps name: a step that failed because the account is not connected. */
export function connectLinksOfSteps(steps: readonly { state?: string; connect_url?: string | null }[]): ConnectLink[] {
  return connectLinksOf(
    "",
    steps.filter((s) => s.state === "failed" && s.connect_url).map((s) => ({ connect_url: s.connect_url ?? undefined })),
  );
}

/** The proposals of a memory space that wait for a decision. */
export function isProposed(status: string): boolean {
  return status === "proposed";
}

/**
 * The installation's id, which the cost report's and the Activity list's `assistant` filters take
 * (ADR 0141 §1; `Assistant.id` since #1657), or `null` when an answer does not say it, so that a page
 * that cannot narrow says so rather than show the organisation's whole spend as the assistant's.
 */
export function installationId(assistant: { slug: string }): string | null {
  const id = (assistant as { id?: unknown }).id;
  return typeof id === "string" && id !== "" ? id : null;
}

// SPDX-License-Identifier: Apache-2.0
// @vitest-environment node
import type { AskKnowledge, Conversation, ConversationPage } from "@tranibor/contracts/api";
import { describe, expect, it } from "vitest";
import { mockApi } from "@/mocks/data";

describe("Ask in the demo (S63-184)", () => {
  it("opens a discussion that has an address, is read back and heads the list", async () => {
    const open = (about: unknown) => mockApi<Conversation>("/me/conversations", { method: "POST", body: JSON.stringify({ org: "acme", about }) });
    const [first, second] = [await open({ kind: "organisation" }), await open({ kind: "project", ref: "billing-api" })];
    expect(first.id).toBeTruthy();
    expect(second.id).not.toBe(first.id);
    expect(second).toMatchObject({ scope_kind: "project", scope_name: "Billing API", turns: 0 });
    expect(await mockApi<Conversation>(`/me/conversations/${first.id}`)).toMatchObject({ id: first.id, messages: [] });
    expect((await mockApi<ConversationPage>("/me/conversations")).items.slice(0, 2).map((d) => d.id)).toEqual([second.id, first.id]);
  });

  it("says what Ask can read, with the bound the page names", async () => {
    const reach = await mockApi<AskKnowledge>("/orgs/acme/ask/knowledge");
    expect(reach.max_bases_per_search).toBeGreaterThan(0);
    expect(reach.bases.map((b) => b.searched_by_ask)).toContain(true);
  });
});

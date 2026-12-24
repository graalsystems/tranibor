// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ConversationView } from "@/components/assistants/conversation-view";
import { en } from "@/lib/i18n/en";
import { fr } from "@/lib/i18n/fr";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => "/conversations/c1" }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", me: { memberships: [] } }) }));

const mocks = vi.hoisted(() => ({
  conversation: vi.fn(),
  conversationActions: vi.fn(),
  myAssistants: vi.fn(),
  memory: vi.fn(),
  conversationFeedback: vi.fn(),
}));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks } };
});

/** ADR 0236 §6: the words an end user never reads on an Ask surface. */
export const BANNED_EN = ["installations?", "agents?", "work items?", "slugs?", "models?", "turns?", "tokens?", "USD", "needs?", "operations?", "bindings?", "launch(?:es|ed|ing)?", "scopes?", "workflow versions?", "raw JSON", "JSON"];
export const BANNED_FR = ["installations?", "agents?", "slugs?", "modèles?", "tours?", "jetons?", "tokens?", "USD", "besoins?", "opérations?", "liaisons?", "lancements?", "périmètres?", "versions? de workflow", "JSON"]; // lang: fr-ok

/**
 * The one sentence S63-55 names in its spec: the badge and the filter "Needs your OK" (the person's
 * own decision waits). "needs" stays banned everywhere else; only this exact text is let through.
 */
export const ALLOWED_NEEDS: Record<string, string> = { "ask.filter.needs_ok": "Needs your OK", "ask.needsOk": "Needs your OK", "ask.home.needsOk": "Needs your OK" };

/**
 * S63-87, asked for by the first real user of an installed assistant: the details of ONE answer, behind a
 * button the person opens (never in the answer, never on screen until asked), name the model and count the
 * tokens. Only these exact labels are let through; "model" and "tokens" stay banned everywhere else.
 */
export const ALLOWED_DETAILS: Record<string, string> = {
  "ask.detailsModel": "Model|Modèle", // lang: fr-ok
  "ask.detailsTokensIn": "Tokens in|Jetons en entrée", // lang: fr-ok
  "ask.detailsTokensOut": "Tokens out|Jetons en sortie", // lang: fr-ok
};

/**
 * S63-92 (ADR 0327, asked for by the product owner): the person chooses the model of a discussion, so what does it
 * says what it chooses: the list's title and, in the mode's menu (ADR 0361 §2), the entry that opens the list.
 * "model" stays banned in every other message.
 */
export const ALLOWED_MODEL_CHOICE: Record<string, string> = {
  "ask.model": "Model|Modèle", // lang: fr-ok
  "ask.modePrecise": "Choose a precise model…|Choisir un modèle précis…", // lang: fr-ok
};

const found = (words: string[], text: string) => words.filter((w) => new RegExp(`(?<![\\p{L}])${w}(?![\\p{L}])`, "iu").test(text));

describe("banned words on the Ask surfaces", () => {
  it("are in no message of the Ask catalogue, in English or in French", () => {
    for (const [catalogue, words] of [[en, BANNED_EN], [fr, BANNED_FR]] as const) {
      for (const [key, value] of Object.entries(catalogue)) {
        if (!key.startsWith("ask.")) continue;
        if (ALLOWED_DETAILS[key]?.split("|").includes(value)) continue;
        if (ALLOWED_MODEL_CHOICE[key]?.split("|").includes(value)) continue;
        // A `{name}` placeholder is not read: what fills it is checked on the rendered screen below.
        const read = ALLOWED_NEEDS[key] === value ? value.replace(/Needs your OK/, "") : value;
        const text = read.replace(/\{\w+\}/g, "");
        expect(found(words, text), `${key}: ${value}`).toEqual([]);
      }
    }
  });

  it("counts the tickets an answer reached as tickets, in English and in French (S63-94)", () => {
    for (const catalogue of [en, fr]) {
      expect(catalogue["ask.reachWorkItems"]).toBe("{n} tickets");
      expect(catalogue["ask.reachWorkItemsOne"]).toBe("1 ticket");
    }
  });

  it("catches a banned word (the check is not vacuous)", () => {
    expect(found(BANNED_EN, "The assistant needs a new token")).toEqual(["tokens?", "needs?"]);
    expect(found(BANNED_EN, "Nothing changes until you decide.")).toEqual([]);
  });

  it("are not on the screen of a discussion with an answer, its sources and a proposed change", async () => {
    mocks.myAssistants.mockResolvedValue({ items: [] });
    mocks.memory.mockResolvedValue({ space: "s", scope: "user", kind: "facts", writes: "agent_proposes", subjects: [] });
    mocks.conversation.mockResolvedValue({
      id: "c1", title: "Rates", agent: "analyst", agent_version: 1, status: "open", turns: 2, cost_usd: 0.12, created_at: "2026-11-10T08:00:00Z", last_activity_at: "2026-11-10T08:05:00Z",
      messages: [
        { role: "user", content: "Why did rates move?" },
        { role: "assistant", content: "Rates rose [1].", response: 1, steps: [{ id: "s", kind: "knowledge", label: "Searched the rate policy", state: "done" }], sources: [{ n: 1, kind: "document", title: "Rate policy", url: "https://docs.example.com/p", read_at: "2026-11-10T08:01:00Z" }] },
      ],
    });
    const proposal = (kind: string) => ({ id: kind, conversation_id: "c1", kind, need: "orders", operation: "place_order", target: { project: "alpha", workflow: "review" }, arguments: { isin: "FR001", quantity: 10, project_slug: "alpha" }, diff: { status: { from: "open", to: "closed" }, notify: true, labels: ["a", "b"], model_slug: "x" }, summary: `Do ${kind}`, status: "proposed", created_at: "2026-11-10T08:00:00Z" });
    mocks.conversationActions.mockResolvedValue({ items: [proposal("write"), proposal("launch")] });
    mocks.conversationFeedback.mockResolvedValue({}); // a pressed thumb is stored at once (S63-168)
    const { container } = render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <ConversationView id="c1" />
      </QueryClientProvider>,
    );
    await screen.findByText("Do launch");
    fireEvent.click(screen.getAllByRole("button", { name: "Bad answer" })[0]!);
    await waitFor(() => expect(screen.getByLabelText("Comment")).toBeInTheDocument());
    const labels = [...container.querySelectorAll("[aria-label],[placeholder],[title]")].map((e) => `${e.getAttribute("aria-label") ?? ""} ${e.getAttribute("placeholder") ?? ""} ${e.getAttribute("title") ?? ""}`);
    const text = `${container.textContent ?? ""} ${labels.join(" ")}`
      .replace("Do launch", "")
      .replace("Do write", "");
    expect(found(BANNED_EN, text)).toEqual([]);
    const diffs = screen.getAllByTestId("action-diff");
    expect(diffs.length).toBe(2);
    for (const diff of diffs) expect(diff.textContent).not.toMatch(/[{}"]/); // not raw JSON
    expect(text).toContain("Status from"); // the diff really was on screen
  });
});

// SPDX-License-Identifier: Apache-2.0
/**
 * S102-28: an Ask discussion shows what it has left to spend, near its box, warns from 80 % of a cap, and a turn
 * refused for its budget says which cap and what to do. Found in production: 3.85 $ of a 5 $ discussion spent
 * without the discussion ever saying so.
 */
import { LOCALE_KEY } from "@/lib/i18n";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AskThread } from "@/components/ask/ask-thread";
import { BudgetLine, budgetRefusalKey, budgetWarnings } from "@/components/ask/budget-line";
import { dispatchEvent, type TurnHandlers } from "@/lib/assistants-api";
import { en } from "@/lib/i18n/en";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => "/ask/c1" }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme", me: { memberships: [] } }) }));

const mocks = vi.hoisted(() => ({
  conversation: vi.fn(),
  conversationActions: vi.fn(),
  myAssistants: vi.fn(),
  cancelTurn: vi.fn(),
  streamTurn: vi.fn(),
  followTurn: vi.fn(),
}));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks }, streamTurn: mocks.streamTurn, followTurn: mocks.followTurn };
});

const relaxed = { conversation_spent_usd: 2.54, conversation_cap_usd: 5, month_spent_usd: 12, month_cap_usd: 50 };
const summary = { id: "c1", title: "A tool", agent: "ask", agent_version: 1, status: "open", turns: 4, cost_usd: 2.54, created_at: "2026-12-20T08:00:00Z", last_activity_at: "2026-12-20T08:05:00Z" };

function wrap(ui: React.ReactNode) {
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>);
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.conversationActions.mockResolvedValue({ items: [] });
  mocks.myAssistants.mockResolvedValue({ items: [] });
});

describe("the budget line (S102-28)", () => {
  it("says what the discussion and the month spent against their caps, discreetly", () => {
    wrap(<BudgetLine budget={relaxed} />);
    const line = screen.getByTestId("budget-line");
    expect(line).toHaveTextContent("$2.54 of $5 spent in this discussion · $12 of $50 this month");
    expect(line).not.toHaveAttribute("role");
    expect(line).not.toHaveTextContent(en["ask.budget.nearConversation"]);
  });

  it("says the month is near too when the discussion is, which extending would not move", () => {
    wrap(<BudgetLine budget={{ ...relaxed, conversation_spent_usd: 4.5, month_spent_usd: 40 }} />);
    const line = screen.getByTestId("budget-line");
    expect(line).toHaveTextContent(en["ask.budget.nearConversation"]);
    expect(line).toHaveTextContent(en["ask.budget.nearMonth"]);
  });

  it("leaves the month out when the installation does not cap it, and shows nothing without a budget", () => {
    const { unmount } = wrap(<BudgetLine budget={{ conversation_spent_usd: 1, conversation_cap_usd: 5, month_spent_usd: null, month_cap_usd: null }} />);
    expect(screen.getByTestId("budget-line")).toHaveTextContent(/^\$1 of \$5 spent in this discussion$/);
    unmount();
    wrap(<BudgetLine budget={null} />);
    expect(screen.queryByTestId("budget-line")).not.toBeInTheDocument();
  });

  it("says which model answers and instead of which, when the month moved the discussion (ADR 0389)", () => {
    const reduced = { ...relaxed, reduced_model: "small-1", reduced_from: "large-1" };
    const { unmount } = wrap(<BudgetLine budget={reduced} labelOf={(name) => name.toUpperCase()} />);
    expect(screen.getByRole("status")).toHaveTextContent(
      "This assistant is near its budget for the month: answers now come from SMALL-1 instead of LARGE-1.",
    );
    unmount();
    wrap(<BudgetLine budget={reduced} />);
    expect(screen.getByRole("status")).toHaveTextContent("answers now come from small-1 instead of large-1");
  });

  it("warns from 80 % of the discussion's cap: extend it", () => {
    expect(budgetWarnings({ ...relaxed, conversation_spent_usd: 3.99 })).toEqual([]);
    wrap(<BudgetLine budget={{ ...relaxed, conversation_spent_usd: 4 }} />);
    const line = screen.getByRole("status");
    expect(line).toHaveTextContent("This discussion is close to its limit: extend it to keep going.");
  });

  it("warns from 80 % of the person's month, the discussion's warning first", () => {
    expect(budgetWarnings({ ...relaxed, month_spent_usd: 40 })).toEqual(["ask.budget.nearMonth"]);
    expect(budgetWarnings({ ...relaxed, month_spent_usd: 40, conversation_spent_usd: 4.5 })).toEqual(["ask.budget.nearConversation", "ask.budget.nearMonth"]);
    expect(budgetWarnings({ ...relaxed, month_spent_usd: 39.9 })).toEqual([]);
  });

  it("says it in French", () => {
    window.localStorage.setItem(LOCALE_KEY, "fr");
    try {
      wrap(<BudgetLine budget={{ ...relaxed, conversation_spent_usd: 4.2 }} />);
      expect(screen.getByRole("status")).toHaveTextContent("Cette discussion approche de sa limite"); // lang: fr-ok
      expect(screen.getByRole("status")).toHaveTextContent("dans cette discussion"); // lang: fr-ok
    } finally {
      window.localStorage.removeItem(LOCALE_KEY);
    }
  });
});

describe("a turn its budget refused (S102-28)", () => {
  it("names the cap the server named, else the discussion's spent cap, else nothing", () => {
    expect(budgetRefusalKey("conversation", relaxed)).toBe("ask.budget.refused.conversation");
    expect(budgetRefusalKey("person_month", relaxed)).toBe("ask.budget.refused.person_month");
    expect(budgetRefusalKey("installation_month", null)).toBe("ask.budget.refused.installation_month");
    expect(budgetRefusalKey("org_month", relaxed)).toBeNull();
    expect(budgetRefusalKey(null, { ...relaxed, conversation_spent_usd: 5 })).toBe("ask.budget.refused.conversation");
    expect(budgetRefusalKey(null, { ...relaxed, month_spent_usd: 50 })).toBe("ask.budget.refused.person_month");
    expect(budgetRefusalKey(null, relaxed)).toBeNull();
  });

  it("carries the cap of the stream's error event to the handler", () => {
    const seen: unknown[][] = [];
    const handlers = { onError: (...args: unknown[]) => seen.push(args) } as unknown as TurnHandlers;
    dispatchEvent("error", { status: 409, detail: "spent", code: "budget_exhausted", cap: "person_month" }, handlers);
    expect(seen).toEqual([["spent", "budget_exhausted", "person_month"]]);
  });

  it("offers to extend the discussion near its cap, sends the cap shown, and says when it failed", async () => {
    const near = { ...relaxed, conversation_spent_usd: 4.2, extension_usd: 5 };
    const onExtend = vi.fn().mockResolvedValueOnce(undefined).mockRejectedValueOnce(new Error("down"));
    const { unmount } = wrap(<BudgetLine budget={near} onExtend={onExtend} />);
    const button = screen.getByRole("button", { name: "Add $5 to this discussion" });
    fireEvent.click(button);
    await waitFor(() => expect(onExtend).toHaveBeenCalledWith(near.conversation_cap_usd));
    await waitFor(() => expect(button).toBeEnabled());
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    fireEvent.click(button);
    expect(await screen.findByRole("alert")).toHaveTextContent(en["ask.budget.extendFailed"]);
    unmount();
    // Far from the cap, or with the month spent, nothing is offered.
    const far = wrap(<BudgetLine budget={{ ...near, conversation_spent_usd: 1 }} onExtend={onExtend} />);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    far.unmount();
    wrap(<BudgetLine budget={{ ...near, extension_usd: null }} onExtend={onExtend} />);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("shows the line near the box, and the refusal says to extend it", async () => {
    mocks.streamTurn.mockImplementation(async (_id: string, _text: string, h: TurnHandlers) => {
      h.onError("the conversation's cap is spent", "budget_exhausted", "conversation");
    });
    const budget = { ...relaxed, conversation_spent_usd: 4.99 };
    wrap(<AskThread id="c1" conversation={{ ...summary, messages: [], budget } as never} />);
    expect(screen.getByRole("status")).toHaveTextContent("$4.99 of $5 spent in this discussion");
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "and the next section?" } });
    fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Enter" });
    expect(await screen.findByText(en["ask.budget.refused.conversation"])).toBeInTheDocument();
    expect(screen.queryByText(en["ask.error.budget_exhausted"])).not.toBeInTheDocument();
  });

  it("says to wait for next month or ask an administrator when the person's month refused it", async () => {
    mocks.streamTurn.mockImplementation(async (_id: string, _text: string, h: TurnHandlers) => {
      h.onError("spent", "budget_exhausted", "person_month");
    });
    wrap(<AskThread id="c1" conversation={{ ...summary, messages: [], budget: relaxed } as never} />);
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "next" } });
    fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Enter" });
    expect(await screen.findByText(/Wait until next month, or ask an administrator/)).toBeInTheDocument();
  });
});

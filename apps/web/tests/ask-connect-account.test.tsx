// SPDX-License-Identifier: Apache-2.0
import { LOCALE_KEY } from "@/lib/i18n";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AskThread } from "@/components/ask/ask-thread";
import { ConnectAccountRedirect, ReturnAfterConnection } from "@/components/assistants/connected-accounts";
import { connectHref, RETURN_KEY, RETURN_TTL_MS, rememberReturn, safeReturn, takeReturn } from "@/lib/connect-return";
import { connectLinksOfSteps, serviceName } from "@/lib/assistants";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => "/conversations/c1" }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", me: { memberships: [] } }) }));

const mocks = vi.hoisted(() => ({
  conversation: vi.fn(),
  conversationActions: vi.fn(),
  myAssistants: vi.fn(),
  conversationFeedback: vi.fn(),
  memory: vi.fn(),
  streamTurn: vi.fn(),
  followTurn: vi.fn(),
  connectAccount: vi.fn(),
}));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks }, streamTurn: mocks.streamTurn, followTurn: mocks.followTurn };
});

const URL_OF = (connector: string) => `https://console.example/me/connected-accounts/${connector}/connect?org=northwind`;
const failed = { id: "s1", kind: "read", label: "Could not read Jira: your account is not connected", state: "failed", connector: "jira", connect_url: URL_OF("jira") };
const summary = { id: "c1", title: "Tickets", agent: "analyst", agent_version: 1, status: "open", turns: 1, cost_usd: 0, created_at: "2026-11-10T08:00:00Z", last_activity_at: "2026-11-10T08:05:00Z" };
const unread = {
  ...summary,
  messages: [
    { role: "user", content: "What is open in Jira?" },
    { role: "assistant", content: "I could not read Jira, so I cannot say.", steps: [failed], sources: [], response: 1 },
  ],
};

function wrap(ui: React.ReactNode) {
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>);
}

beforeEach(() => {
  vi.clearAllMocks();
  window.sessionStorage.clear();
  mocks.conversationActions.mockResolvedValue({ items: [] });
  mocks.myAssistants.mockResolvedValue({ items: [] });
  mocks.memory.mockResolvedValue({ space: "s", scope: "user", kind: "facts", writes: "agent_proposes", subjects: [] });
  mocks.conversation.mockResolvedValue(unread);
});

afterEach(() => {
  window.localStorage.removeItem(LOCALE_KEY);
  vi.unstubAllGlobals();
});

describe("a source that was not read because the account is not connected", () => {
  it("shows the failed step in plain words and a card that connects the account and comes back here", () => {
    wrap(<AskThread id="c1" conversation={unread as never} />);
    const card = screen.getByTestId("connect-cards");
    expect(within(card).getByText("Connect your Jira account")).toBeInTheDocument();
    expect(within(card).getByText(/Jira was not read for this answer/)).toBeInTheDocument();
    const link = within(card).getByRole("link", { name: "Connect Jira" });
    expect(link).toHaveAttribute("href", `/me/connected-accounts/jira/connect?org=northwind&return=${encodeURIComponent("/conversations/c1")}`);
    fireEvent.click(screen.getByText("Read 1 thing", { exact: false }));
    expect(screen.getByText("Could not read Jira: your account is not connected")).toBeInTheDocument();
    expect(screen.getByLabelText("did not work")).toBeInTheDocument();
  });

  it("says it in French, step and card, when the locale is French", () => {
    window.localStorage.setItem(LOCALE_KEY, "fr");
    wrap(<AskThread id="c1" conversation={unread as never} />);
    expect(screen.getByText("Connectez votre compte Jira")).toBeInTheDocument(); // lang: fr-ok
    expect(screen.getByRole("link", { name: "Connecter Jira" })).toBeInTheDocument();
    fireEvent.click(screen.getByTestId("steps-summary").querySelector("summary") as HTMLElement);
    expect(screen.getByText("Lecture de Jira impossible : votre compte n'est pas connecté")).toBeInTheDocument(); // lang: fr-ok
  });

  it("shows no card for an answer whose steps all worked", () => {
    const ok = { ...unread, messages: [unread.messages[0], { ...unread.messages[1], steps: [{ ...failed, state: "done", connector: undefined, connect_url: undefined }] }] };
    wrap(<AskThread id="c1" conversation={ok as never} />);
    expect(screen.queryByTestId("connect-cards")).not.toBeInTheDocument();
  });

  it("shows the card while the turn runs, once, and not twice when the answer is saved", async () => {
    mocks.streamTurn.mockImplementation(async (_id: string, _text: string, h: Record<string, (x: unknown) => void>) => {
      h.onStep!({ ...failed, label: "Reading Jira", state: "started", connector: undefined, connect_url: undefined });
      h.onStep!(failed);
      h.onDelta!("I could not read Jira.");
      h.onDone!({ status: "completed", missing_accounts: [{ need: "jira", connect_url: URL_OF("jira") }] });
    });
    wrap(<AskThread id="c1" conversation={{ ...summary, messages: [] } as never} />);
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "What is open in Jira?" } });
    fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Enter" });
    await waitFor(() => expect(screen.getAllByRole("link", { name: "Connect Jira" })).toHaveLength(1));
  });

  it("does not repeat the card of the saved answer when the turn that made it also reports it", async () => {
    // The saved answer already carries the card; the turn's own report of the same account adds none.
    mocks.streamTurn.mockImplementation(async (_id: string, _text: string, h: Record<string, (x: unknown) => void>) => {
      h.onDone!({ status: "completed", missing_accounts: [{ need: "jira", connect_url: URL_OF("jira") }] });
    });
    wrap(<AskThread id="c1" conversation={unread as never} />);
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Again" } });
    fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Enter" });
    await waitFor(() => expect(mocks.streamTurn).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.getAllByRole("link", { name: "Connect Jira" })).toHaveLength(1);
  });

  it("reads the links of failed steps only, in order, once each", () => {
    const steps = [failed, { ...failed, id: "s2" }, { ...failed, id: "s3", connect_url: URL_OF("bank"), connector: "bank" }, { id: "s4", state: "done", connect_url: URL_OF("x") }];
    expect(connectLinksOfSteps(steps).map((l) => l.connector)).toEqual(["jira", "bank"]);
    expect(serviceName("microsoft-365")).toBe("Microsoft 365");
    expect(serviceName("jira")).toBe("Jira");
  });
});

describe("coming back to the discussion", () => {
  it("keeps only a path of this console", () => {
    expect(safeReturn("/conversations/c1?x=1")).toBe("/conversations/c1?x=1");
    for (const bad of ["https://evil.example/", "//evil.example", "/\\evil.example", "javascript:alert(1)", "", null, undefined, "/a\nb"]) {
      expect(safeReturn(bad)).toBeNull();
    }
    expect(connectHref("/me/connected-accounts/jira/connect?org=n", "//evil.example")).toBe("/me/connected-accounts/jira/connect?org=n");
  });

  it("remembers the discussion when the connection starts, and the landing page takes the person back, once", async () => {
    const assign = vi.fn();
    vi.stubGlobal("location", { assign, search: "" });
    mocks.connectAccount.mockResolvedValue({ authorization_url: "https://jira.example/consent" });
    render(<ConnectAccountRedirect connector="jira" org="northwind" returnTo="/conversations/c1" />);
    await waitFor(() => expect(assign).toHaveBeenCalledWith("https://jira.example/consent"));
    expect(window.sessionStorage.getItem(RETURN_KEY)).toContain("/conversations/c1");

    const onReturn = vi.fn();
    render(<ReturnAfterConnection onReturn={onReturn} />);
    expect(onReturn).toHaveBeenCalledWith("/conversations/c1");
    expect(window.sessionStorage.getItem(RETURN_KEY)).toBeNull();
    const again = vi.fn();
    render(<ReturnAfterConnection onReturn={again} />);
    expect(again).not.toHaveBeenCalled();
  });

  it("forgets an old return and never keeps an unsafe one", () => {
    rememberReturn("/conversations/c1", 1_000);
    expect(takeReturn(1_000 + RETURN_TTL_MS + 1)).toBeNull();
    rememberReturn("/conversations/c1", 1_000);
    rememberReturn("https://evil.example/");
    expect(takeReturn()).toBeNull();
  });

  it("a connection started from the accounts page does not inherit an abandoned return", async () => {
    vi.stubGlobal("location", { assign: vi.fn(), search: "" });
    mocks.connectAccount.mockResolvedValue({ authorization_url: "https://jira.example/consent" });
    rememberReturn("/conversations/old");
    render(<ConnectAccountRedirect connector="jira" org="northwind" />);
    await waitFor(() => expect(mocks.connectAccount).toHaveBeenCalled());
    await waitFor(() => expect(window.sessionStorage.getItem(RETURN_KEY)).toBeNull());
  });
});

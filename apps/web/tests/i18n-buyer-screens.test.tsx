// SPDX-License-Identifier: Apache-2.0
// The French rendering of the screens a buyer reads first (ADR 0241). The expected texts are read from the
// French catalogue, so that no French is written here (ADR 0098), and each is checked to differ from English.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DecisionBar } from "@/components/decision-bar";
import { InboxView } from "@/components/inbox-view";
import { LiveIndicator } from "@/components/live/live-kit";
import { LOCALE_KEY, translate } from "@/lib/i18n";
import { en } from "@/lib/i18n/en";
import { fr } from "@/lib/i18n/fr";
import { nextStep } from "@/lib/next-step";
import type { WorkItemDto, WorkItemJourney } from "@/lib/types";

vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme" }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  const empty = { items: [], meta: { has_more: false, next_cursor: null } };
  return {
    ...real,
    api: {
      ...real.api,
      projects: vi
        .fn()
        .mockResolvedValue({ items: [], meta: { has_more: false } }),
      workItems: vi
        .fn()
        .mockResolvedValue({ items: [], meta: { has_more: false } }),
      myPending: vi.fn().mockResolvedValue({ items: [] }),
      orgActions: vi.fn().mockResolvedValue(empty),
      budgetAlerts: vi.fn().mockResolvedValue(empty),
      orgEgress: vi.fn().mockResolvedValue({
        mode: "enforce",
        ceiling: {},
        rules: [],
        requests: [],
        can_decide: false,
      }),
      decide: vi.fn(),
    },
  };
});

const french = (
  key: keyof typeof en,
  values?: Record<string, string | number>,
) => translate("fr", key, values);
const item = (fields: Partial<WorkItemDto> = {}) =>
  ({
    id: "w1",
    project_slug: "sourcing",
    tracker_key: "S-1",
    title: "Steel brackets",
    state: "received",
    state_display: "Offers received",
    created_at: "2026-11-30T09:00:00Z",
    totals: {},
    ...fields,
  }) as WorkItemDto;
const journey = (fields: Partial<WorkItemJourney> = {}) =>
  ({
    work_item_id: "w1",
    state: "received",
    closed: false,
    graph: { nodes: [], edges: [] },
    process: [],
    moves: [],
    steps: [],
    ...fields,
  }) as WorkItemJourney;

beforeEach(() => window.localStorage.setItem(LOCALE_KEY, "fr"));
afterEach(() => window.localStorage.removeItem(LOCALE_KEY));

describe("the console's catalogue (ADR 0241)", () => {
  it("translates every key the buyer screens use, rather than repeating the English", () => {
    const screens = (Object.keys(en) as (keyof typeof en)[]).filter((key) =>
      /^(next|decision|item|inbox|board)\./.test(key),
    );
    expect(screens.length).toBeGreaterThan(50);
    for (const key of screens)
      expect([key, fr[key]]).not.toEqual([key, en[key]]);
  });

  it("writes the same placeholders in French as in English, for every key", () => {
    const names = (message: string) =>
      [...message.matchAll(/\{(\w+)\}/g)].map((match) => match[1]).sort();
    for (const key of Object.keys(en) as (keyof typeof en)[])
      expect([key, names(fr[key])]).toEqual([key, names(en[key])]);
  });
});

describe("a work item's next step, in French", () => {
  it("says a ticket filed without being started is not started, and offers to start it", () => {
    const next = nextStep(item(), journey(), french);
    expect(next.title).toBe(french("next.notStarted.title"));
    expect(next.detail).toContain("Offers received");
    expect(next.action).toEqual({ kind: "start" });
  });

  it("names the decision a person is expected to take, with its gesture", () => {
    const next = nextStep(
      item({
        pending_request: {
          id: "r1",
          kind: "approval",
          payload: {},
          requested_at: "2026-11-30T09:00:00Z",
        } as never,
      }),
      journey({ moves: [{ kind: "auto" } as never] }),
      french,
    );
    expect(next.title).toBe(
      french("next.request.approval", {
        subject: french("next.request.thisTicket"),
      }),
    );
    expect(next.action).toEqual({
      kind: "decide",
      label: french("next.action.decide"),
    });
  });

  it("stays English when no translator is given", () => {
    expect(nextStep(item(), journey()).title).toBe("Not started");
  });
});

describe("the decision gestures, in French", () => {
  it("approves and sends back in the person's language", () => {
    render(<DecisionBar itemId="w1" />);
    expect(
      screen.getByRole("button", { name: french("decision.approve") }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: french("decision.sendBack") }),
    ).toBeInTheDocument();
    expect(
      screen.getByPlaceholderText(french("decision.sendBackPlaceholder")),
    ).toBeInTheDocument();
  });
});

describe("the inbox, in French", () => {
  it("titles the page, its tickets and their two tabs in French", async () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <InboxView heading="h2" />
      </QueryClientProvider>,
    );
    expect(
      await screen.findByRole("heading", { name: french("inbox.title") }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("tab", { name: french("inbox.tabMine", { count: 0 }) }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("tab", {
        name: french("inbox.tabOthers", { count: 0 }),
      }),
    ).toBeInTheDocument();
    expect(
      await screen.findByText(french("inbox.emptyMineTitle")),
    ).toBeInTheDocument();
  });
});

describe("the board's live badge, in French", () => {
  it("says live and reconnecting in the person's language", () => {
    const { rerender } = render(
      <LiveIndicator connection="live" wall={false} />,
    );
    expect(screen.getByTestId("live-indicator").textContent).toBe(
      french("board.live"),
    );
    expect(french("board.live")).not.toBe(en["board.live"]);
    rerender(<LiveIndicator connection="reconnecting" wall={false} />);
    expect(screen.getByTestId("live-indicator").textContent).toBe(
      french("board.reconnecting"),
    );
  });
});

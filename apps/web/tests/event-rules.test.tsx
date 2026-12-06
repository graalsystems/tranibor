// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import EventRulesPage from "@/app/me/event-rules/page";
import { api } from "@/lib/api";
import type { EventProposal, EventRule, PendingItem } from "@/lib/types";

/**
 * The console's page of a person's own event rules and proposals (S89-71, ADR 0267 §9-§11): the rules in their
 * order, a form that cannot write a `task` or a `start` rule for events from anyone (the API refuses it too: a
 * 422), and the proposals their `propose` rules filed, which only this session confirms or refuses.
 */
vi.mock("next/navigation", () => ({ usePathname: () => "/me/event-rules", useRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme", me: null }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      myEventRules: vi.fn(),
      createMyEventRule: vi.fn(),
      deleteMyEventRule: vi.fn(),
      myPending: vi.fn(),
      myEventProposal: vi.fn(),
      confirmMyEventProposal: vi.fn(),
      refuseMyEventProposal: vi.fn(),
    },
  };
});

const rule = (changes: Partial<EventRule> = {}): EventRule => ({
  id: "r1",
  org: "acme",
  name: "Slack mentions",
  position: 0,
  enabled: true,
  connectors: ["slack-main"],
  kinds: ["mention"],
  from: "me",
  where: {},
  contains: null,
  action: "notify",
  limit_per_hour: 10,
  target: {},
  created_at: "2026-12-01T10:00:00Z",
  ...changes,
});

const proposal = (changes: Partial<EventProposal> = {}): EventProposal => ({
  id: "p1",
  org: "acme",
  project_slug: "web",
  workflow: "triage",
  title: "Rule Slack to triage",
  fields: { text: "please look" },
  permalink: "https://acme.slack.com/archives/C1/p1",
  source: "slack",
  status: "proposed",
  created_at: "2026-12-02T10:00:00Z",
  expires_at: "2026-12-09T10:00:00Z",
  ...changes,
});

const pending = (id: string): PendingItem => ({
  kind: "event_proposal",
  id,
  what: "Rule Slack to triage",
  where: { org: "acme", project_slug: "web" },
  since: "2026-12-02T10:00:00Z",
  decision: { method: "POST", path: `/me/event-proposals/${id}/confirm`, url: "/me/event-rules" },
});

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <EventRulesPage />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.myEventRules).mockResolvedValue({ items: [rule()] });
  vi.mocked(api.myPending).mockResolvedValue({ items: [] });
  vi.mocked(api.createMyEventRule).mockResolvedValue(rule({ id: "r2" }));
  vi.mocked(api.deleteMyEventRule).mockResolvedValue(undefined);
});

describe("my event rules (S89-71)", () => {
  it("lists my rules in their order, and reads them in the session's organisation", async () => {
    vi.mocked(api.myEventRules).mockResolvedValue({
      items: [rule(), rule({ id: "r2", name: "Ask me", position: 1, action: "propose", from: "anyone" })],
    });
    show();
    const rows = await screen.findAllByTestId(/^event-rule-/);
    expect(rows.map((row) => row.getAttribute("data-testid"))).toEqual(["event-rule-r1", "event-rule-r2"]);
    expect(within(rows[1]!).getByText("Ask me")).toBeTruthy();
    expect(api.myEventRules).toHaveBeenCalledWith("acme");
  });

  it("offers no task or start rule for events from anyone, and writes the rule it was given", async () => {
    show();
    const from = (await screen.findByLabelText("Events from")) as HTMLSelectElement;
    const action = screen.getByLabelText("Action") as HTMLSelectElement;
    fireEvent.change(action, { target: { value: "task" } });
    fireEvent.change(from, { target: { value: "anyone" } });
    // The form refuses before the API has to: `from` goes back to the person's own events.
    expect(from.value).toBe("me");
    fireEvent.change(action, { target: { value: "propose" } });
    fireEvent.change(from, { target: { value: "anyone" } });
    expect(from.value).toBe("anyone");
    fireEvent.change(action, { target: { value: "start" } });
    expect(from.value).toBe("me");

    fireEvent.change(action, { target: { value: "propose" } });
    fireEvent.change(from, { target: { value: "anyone" } });
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Triage asks" } });
    fireEvent.change(screen.getByLabelText("Project"), { target: { value: "web" } });
    fireEvent.change(screen.getByLabelText("Workflow"), { target: { value: "triage" } });
    fireEvent.click(screen.getByRole("button", { name: "Add the rule" }));
    await waitFor(() => expect(api.createMyEventRule).toHaveBeenCalledTimes(1));
    expect(api.createMyEventRule).toHaveBeenCalledWith(
      expect.objectContaining({
        org: "acme",
        name: "Triage asks",
        action: "propose",
        from: "anyone",
        target: { project: "web", workflow: "triage" },
      }),
    );
  });

  it("shows the API's refusal of a rule and deletes one", async () => {
    vi.mocked(api.createMyEventRule).mockRejectedValue(new Error("a person keeps at most 50 rules"));
    show();
    fireEvent.change(await screen.findByLabelText("Name"), { target: { value: "One too many" } });
    fireEvent.click(screen.getByRole("button", { name: "Add the rule" }));
    expect(await screen.findByText("a person keeps at most 50 rules")).toBeTruthy();
    fireEvent.click(within(screen.getByTestId("event-rule-r1")).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(api.deleteMyEventRule).toHaveBeenCalledWith("r1"));
  });
});

describe("my event proposals (S89-71)", () => {
  beforeEach(() => {
    vi.mocked(api.myPending).mockResolvedValue({ items: [pending("p1"), { ...pending("h1"), kind: "human_step" }] });
    vi.mocked(api.myEventProposal).mockResolvedValue(proposal());
    vi.mocked(api.confirmMyEventProposal).mockResolvedValue(proposal({ status: "confirmed" }));
    vi.mocked(api.refuseMyEventProposal).mockResolvedValue(proposal({ status: "refused", reason: "not mine" }));
  });

  it("lists only the proposals, with the fields they carry and their link", async () => {
    show();
    const card = await screen.findByTestId("event-proposal-p1");
    expect(within(card).getByText("Rule Slack to triage")).toBeTruthy();
    expect(await within(card).findByText("please look")).toBeTruthy();
    expect(within(card).getByRole("link", { name: "Open the message" }).getAttribute("href")).toBe(
      "https://acme.slack.com/archives/C1/p1",
    );
    expect(screen.queryByTestId("event-proposal-h1")).toBeNull();
    expect(api.myEventProposal).toHaveBeenCalledTimes(1);
  });

  it("confirms in my own session", async () => {
    show();
    const card = await screen.findByTestId("event-proposal-p1");
    fireEvent.click(within(card).getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(api.confirmMyEventProposal).toHaveBeenCalledWith("p1"));
  });

  it("refuses only with a reason", async () => {
    show();
    const card = await screen.findByTestId("event-proposal-p1");
    fireEvent.click(within(card).getByRole("button", { name: "Refuse" }));
    expect(api.refuseMyEventProposal).not.toHaveBeenCalled();
    fireEvent.change(within(card).getByLabelText("Why"), { target: { value: "not mine" } });
    fireEvent.click(within(card).getByRole("button", { name: "Refuse" }));
    await waitFor(() => expect(api.refuseMyEventProposal).toHaveBeenCalledWith("p1", "not mine"));
  });

  it("says why a confirmation did not happen, and keeps the proposal", async () => {
    vi.mocked(api.confirmMyEventProposal).mockRejectedValue(new Error("the workflow is no longer published"));
    show();
    const card = await screen.findByTestId("event-proposal-p1");
    fireEvent.click(within(card).getByRole("button", { name: "Confirm" }));
    expect(await within(card).findByText("the workflow is no longer published")).toBeTruthy();
    expect(screen.getByTestId("event-proposal-p1")).toBeTruthy();
  });
});

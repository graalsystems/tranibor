// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import NewEventRulePage from "@/app/me/event-rules/new/page";
import EventRulesPage from "@/app/me/event-rules/page";
import { parseFields } from "@/components/event-rules/event-rules";
import { api } from "@/lib/api";
import type { EventProposal, EventRule, PendingItem } from "@/lib/types";

/**
 * The console's page of a person's own event rules and proposals (S89-71, ADR 0273 §9-§11): the rules in their
 * order, a form that cannot write a `task` or a `start` rule for events from anyone (the API refuses it too: a
 * 422), and the proposals their `propose` rules filed, which only this session confirms or refuses.
 */
const push = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({ usePathname: () => "/me/event-rules", useRouter: () => ({ push }) }));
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

function show(Page: () => React.ReactNode = EventRulesPage) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <Page />
    </QueryClientProvider>,
  );
}

/** The creation page of the rules (ADR 0265 §4). */
const showNew = () => show(NewEventRulePage);

/** A rule's row: the row its testid'd name cell sits in. */
const rowOf = (id: string) => within(screen.getByTestId(`event-rule-${id}`).closest("tr")!);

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
    expect(rowOf("r2").getByText("Ask me")).toBeTruthy();
    expect(rowOf("r2").getByText("Propose a work item")).toBeTruthy();
    expect(rowOf("r2").getByText("anyone")).toBeTruthy();
    expect(api.myEventRules).toHaveBeenCalledWith("acme");
  });

  it("is a list: searched, with Create on a page of its own and no inline form (ADR 0265)", async () => {
    vi.mocked(api.myEventRules).mockResolvedValue({
      items: [rule(), rule({ id: "r2", name: "Ask me", position: 1, action: "propose", from: "anyone" })],
    });
    show();
    await screen.findByTestId("event-rule-r1");
    expect(screen.getByRole("link", { name: "Add a rule" })).toHaveAttribute("href", "/me/event-rules/new");
    expect(screen.queryByRole("button", { name: "Add the rule" })).toBeNull();
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "propose" } });
    expect(screen.queryByTestId("event-rule-r1")).toBeNull();
    expect(screen.getByTestId("event-rule-r2")).toBeTruthy();
  });

  it("offers no task or start rule for events from anyone, and writes the rule it was given", async () => {
    showNew();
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
    await waitFor(() => expect(push).toHaveBeenCalledWith("/me/event-rules"));
  });

  it("shows the API's refusal of a rule, and stays on the page", async () => {
    vi.mocked(api.createMyEventRule).mockRejectedValue(new Error("a person keeps at most 50 rules"));
    showNew();
    fireEvent.change(await screen.findByLabelText("Name"), { target: { value: "One too many" } });
    fireEvent.click(screen.getByRole("button", { name: "Add the rule" }));
    expect(await screen.findByText("a person keeps at most 50 rules")).toBeTruthy();
    expect(push).not.toHaveBeenCalled();
  });

  it("deletes the ticked rules after a confirmation, and reads the list again", async () => {
    vi.mocked(api.myEventRules)
      .mockResolvedValueOnce({ items: [rule(), rule({ id: "r2", name: "Second", position: 1 })] })
      .mockResolvedValueOnce({ items: [rule({ id: "r2", name: "Second", position: 1 })] });
    show();
    expect(await screen.findByTestId("event-rule-r1")).toBeTruthy();
    fireEvent.click(rowOf("r1").getByRole("checkbox", { name: "Select this row" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(screen.getByTestId("confirmation")).toHaveTextContent("Delete 1 rule(s): Slack mentions?");
    expect(api.deleteMyEventRule).not.toHaveBeenCalled();
    fireEvent.click(within(screen.getByTestId("confirmation")).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(api.deleteMyEventRule).toHaveBeenCalledWith("r1"));
    await waitFor(() => expect(screen.queryByTestId("event-rule-r1")).toBeNull());
    expect(screen.getByTestId("event-rule-r2")).toBeTruthy();
    expect(api.myEventRules).toHaveBeenCalledTimes(2);
  });

  it("links to the My accounts card, where a Slack, Teams or Notion account is linked", async () => {
    show();
    expect((await screen.findByRole("link", { name: "My accounts" })).getAttribute("href")).toBe(
      "/account#linked-accounts",
    );
  });

  it("writes the fields a proposal takes from the event, and refuses a line that is not name=/pointer", async () => {
    showNew();
    fireEvent.change(await screen.findByLabelText("Action"), { target: { value: "propose" } });
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Triage" } });
    fireEvent.change(screen.getByLabelText("Project"), { target: { value: "web" } });
    fireEvent.change(screen.getByLabelText("Workflow"), { target: { value: "triage" } });
    fireEvent.change(screen.getByLabelText("Fields taken from the event"), {
      target: { value: "text=/text\nlink = /permalink\nbroken" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add the rule" }));
    expect(await screen.findByText(/^Each line must read/)).toBeTruthy();
    expect(api.createMyEventRule).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText("Fields taken from the event"), {
      target: { value: "text=/text\nlink = /permalink" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add the rule" }));
    await waitFor(() => expect(api.createMyEventRule).toHaveBeenCalledTimes(1));
    expect(api.createMyEventRule).toHaveBeenCalledWith(
      expect.objectContaining({
        target: { project: "web", workflow: "triage", fields: { text: "/text", link: "/permalink" } },
      }),
    );
  });

  it("offers no fields for the other actions", async () => {
    showNew();
    await screen.findByLabelText("Action");
    expect(screen.queryByLabelText("Fields taken from the event")).toBeNull();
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

  it("says why a confirmation did not happen, and keeps the proposal until one is confirmed", async () => {
    // The server's list is the truth: it holds the proposal until a confirmation succeeds, then drops it.
    let confirmed = false;
    vi.mocked(api.myPending).mockImplementation(async () => ({ items: confirmed ? [] : [pending("p1")] }));
    vi.mocked(api.confirmMyEventProposal)
      .mockRejectedValueOnce(new Error("the workflow is no longer published"))
      .mockImplementationOnce(async () => {
        confirmed = true;
        return proposal({ status: "confirmed" });
      });
    show();
    const card = await screen.findByTestId("event-proposal-p1");
    fireEvent.click(within(card).getByRole("button", { name: "Confirm" }));
    expect(await within(card).findByText("the workflow is no longer published")).toBeTruthy();
    // A failed confirmation does not even ask the list again.
    expect(api.myPending).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId("event-proposal-p1")).toBeTruthy();
    fireEvent.click(within(card).getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(screen.queryByTestId("event-proposal-p1")).toBeNull());
    expect(api.myPending).toHaveBeenCalledTimes(2);
  });

  it("drops a refused proposal from the list", async () => {
    let refused = false;
    vi.mocked(api.myPending).mockImplementation(async () => ({ items: refused ? [] : [pending("p1")] }));
    vi.mocked(api.refuseMyEventProposal).mockImplementation(async () => {
      refused = true;
      return proposal({ status: "refused", reason: "not mine" });
    });
    show();
    const card = await screen.findByTestId("event-proposal-p1");
    fireEvent.change(within(card).getByLabelText("Why"), { target: { value: "not mine" } });
    fireEvent.click(within(card).getByRole("button", { name: "Refuse" }));
    await waitFor(() => expect(screen.queryByTestId("event-proposal-p1")).toBeNull());
  });
});

describe("parseFields (S89-71)", () => {
  it("reads name=/pointer lines, ignoring blanks and padding", () => {
    expect(parseFields(" a = /x/y \n\n b=/z ")).toEqual({ a: "/x/y", b: "/z" });
  });

  it("refuses a pointer without a leading slash, a line without a name or an equals sign", () => {
    expect(parseFields("a=b")).toBeNull();
    expect(parseFields("=/b")).toBeNull();
    expect(parseFields("a/b")).toBeNull();
  });

  it("splits at the first equals sign only: an equals sign may sit inside the pointer", () => {
    expect(parseFields("a=/b=c")).toEqual({ a: "/b=c" });
  });
});

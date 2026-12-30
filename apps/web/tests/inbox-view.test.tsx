import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { InboxView } from "@/components/inbox-view";

vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme" }) }));
const workItems = vi.hoisted(() => vi.fn());
const myPending = vi.hoisted(() => vi.fn());
const decide = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      projects: vi.fn().mockResolvedValue({
        items: [{ slug: "billing-api" }, { slug: "checkout-web" }],
        meta: { has_more: false },
      }),
      workItems,
      myPending,
      decide,
      orgActions: vi.fn().mockResolvedValue({
        items: [
          {
            id: "a1",
            title: "Open a billing account",
            project_slug: "billing-api",
            status: "pending_approval",
            proposed_by: "agent:x",
          },
          {
            id: "a2",
            title: "Order a checkout laptop",
            project_slug: "checkout-web",
            status: "pending_approval",
            proposed_by: "agent:x",
          },
        ],
        meta: { has_more: false, next_cursor: null },
      }),
      budgetAlerts: vi.fn().mockResolvedValue({
        items: [],
        meta: { has_more: false, next_cursor: null },
      }),
      orgEgress: vi.fn().mockResolvedValue({
        mode: "enforce",
        ceiling: {},
        rules: [],
        requests: [],
        can_decide: false,
      }),
    },
  };
});

function mount(project?: string) {
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <InboxView project={project} heading="h2" />
    </QueryClientProvider>,
  );
}

function view(project?: string) {
  workItems.mockResolvedValue({ items: [], meta: { has_more: false } });
  myPending.mockResolvedValue({ items: [] });
  mount(project);
}

/** The list of waiting entries, once read. */
const list = () => screen.findByTestId("inbox-list");
/** The selected entry, whole. */
const detail = () => screen.getByTestId("inbox-detail");

describe("the project's inbox (S39-04)", () => {
  it("lists the project's action and not another project's, and links to the organisation's inbox", async () => {
    view("billing-api");
    expect(
      within(await list()).getByText("Open a billing account"),
    ).toBeInTheDocument();
    expect(screen.queryByText("Order a checkout laptop")).toBeNull();
    expect(
      screen.getByRole("link", { name: /whole organisation/ }),
    ).toHaveAttribute("href", "/inbox");
  });

  it("reads the tickets of that project only", async () => {
    workItems.mockClear();
    view("billing-api");
    await list();
    expect(workItems.mock.calls.map((c) => c[0])).toEqual(["billing-api"]);
  });

  it("without a project, lists everything and has no link to itself", async () => {
    view();
    const rows = await list();
    expect(
      within(rows).getByText("Order a checkout laptop"),
    ).toBeInTheDocument();
    expect(
      within(rows).getByText("Open a billing account"),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("link", { name: /whole organisation/ }),
    ).toBeNull();
  });
});

describe("an imported request in the inbox (ADR 0216)", () => {
  it("is listed with the badge, and says what deciding it does", async () => {
    workItems.mockResolvedValue({
      items: [
        {
          id: "w9",
          project_slug: "billing-api",
          tracker_key: "demo:inv-150",
          title: "Localised reminders",
          state: "in_progress",
          imported: true,
          pending_request: {
            id: "r9",
            work_item_id: "w9",
            kind: "approval",
            payload: { summary: "Approve the specification?" },
            requested_at: "2026-11-05T09:40:00Z",
          },
        },
      ],
      meta: { has_more: false },
    });
    myPending.mockResolvedValue({ items: [step("w9", "r9")] });
    mount("billing-api");
    const ticket = await screen.findByTestId("waiting-w9");
    expect(ticket).toHaveTextContent("Imported");
    expect(screen.getByTestId("imported-decision-w9")).toHaveTextContent(
      "nothing follows from it",
    );
    expect(screen.getByTestId("imported-badge")).toHaveAttribute(
      "title",
      expect.stringContaining("demonstration history"),
    );
  });
});

describe("a work item others wait for, in the inbox (LEARNING, 2026-12-20)", () => {
  it("says how many it holds back, in its row and its detail", async () => {
    workItems.mockResolvedValue({
      items: [
        {
          id: "w7",
          project_slug: "billing-api",
          tracker_key: "acme/billing-api#7",
          title: "Separate content host",
          state: "needs_human",
          blocked_by: [],
          pending_request: {
            id: "r7",
            work_item_id: "w7",
            kind: "approval",
            payload: { summary: "Approve the scope change?" },
            requested_at: "2026-12-20T13:00:00Z",
          },
        },
        {
          id: "w6",
          project_slug: "billing-api",
          tracker_key: "acme/billing-api#6",
          title: "DNS for the content host",
          state: "inbox",
          closed_at: null,
          blocked_by: [{ id: "w7", tracker_key: "acme/billing-api#7", project_slug: "billing-api", title: "Separate content host", closed: false }],
        },
      ],
      meta: { has_more: false },
    });
    myPending.mockResolvedValue({ items: [step("w7", "r7")] });
    mount("billing-api");
    expect(await screen.findByTestId("blocks-w7")).toHaveTextContent("holds 1 back");
    expect(within(detail()).getByText("1 open work item(s) wait for this one")).toBeInTheDocument();
  });
});

describe("a pull request approval in the inbox (S101-06, ADR 0331)", () => {
  it("shows the risk, the verdicts and the suggestions the steps answered", async () => {
    workItems.mockResolvedValue({
      items: [
        {
          id: "w8",
          project_slug: "billing-api",
          tracker_key: "acme/billing-api#8",
          title: "Role change",
          state: "awaiting_pr_approval",
          pending_request: {
            id: "r8",
            work_item_id: "w8",
            kind: "approval",
            payload: {
              summary: "Approve the move to Pull request approved?",
              change_brief: {
                risk: "high",
                size: "M",
                verdicts: [{ step: "t-review", by: "reviewer", output: "verdict", value: "approve" }],
                suggestions: [
                  { step: "t-review", by: "reviewer", output: "review_markdown", text: "Name the constant." },
                ],
              },
            },
            requested_at: "2026-12-17T11:00:00Z",
          },
        },
      ],
      meta: { has_more: false },
    });
    myPending.mockResolvedValue({ items: [step("w8", "r8")] });
    mount("billing-api");
    const brief = await screen.findByTestId("change-brief");
    expect(within(brief).getByTestId("brief-risk")).toHaveTextContent("High");
    expect(within(brief).getByTestId("brief-verdict")).toHaveTextContent("Reviewerapprove");
    expect(within(brief).getByTestId("brief-suggestions")).toHaveTextContent("Name the constant.");
  });

  it("shows them for a task too: a human step with a form approves the pull request (LEARNING-187)", async () => {
    workItems.mockResolvedValue({
      items: [
        {
          id: "w7",
          project_slug: "billing-api",
          tracker_key: "acme/billing-api#7",
          title: "Separate content host",
          state: "awaiting_pr_approval",
          pending_request: {
            id: "r7",
            work_item_id: "w7",
            kind: "task",
            payload: {
              title: "Approve the pull request",
              change_brief: {
                risk: "medium",
                verdicts: [{ step: "t-review", by: "reviewer", output: "verdict", value: "approve" }],
              },
            },
            requested_at: "2026-12-20T11:00:00Z",
          },
        },
      ],
      meta: { has_more: false },
    });
    myPending.mockResolvedValue({ items: [step("w7", "r7")] });
    mount("billing-api");
    const brief = await screen.findByTestId("change-brief");
    expect(within(brief).getByTestId("brief-risk")).toHaveTextContent("Medium");
    expect(within(brief).getByTestId("brief-verdict")).toHaveTextContent("Reviewerapprove");
  });
});

describe("an imported governed action in the inbox (ADR 0216, point 14)", () => {
  it("carries the badge beside its title, and a live one does not", async () => {
    const { api } = await import("@/lib/api");
    vi.mocked(api.orgActions).mockResolvedValueOnce({
      items: [
        {
          id: "a7",
          title: "Record the warranty decision",
          project_slug: "billing-api",
          status: "pending_approval",
          proposed_by: {},
          imported: true,
        },
        {
          id: "a8",
          title: "Open a billing account",
          project_slug: "billing-api",
          status: "pending_approval",
          proposed_by: {},
        },
      ],
      meta: { has_more: false, next_cursor: null },
    } as never);
    view("billing-api");
    await list();
    expect(screen.getByTestId("action-a7")).toHaveTextContent("Imported");
    fireEvent.click(screen.getByTestId("entry-action:a8"));
    expect(screen.getByTestId("action-a8")).not.toHaveTextContent("Imported");
    expect(
      within(detail()).getByRole("link", { name: "Review and decide" }),
    ).toHaveAttribute("href", "/p/billing-api/actions/a8");
  });
});

/** A `human_step` of `GET /me/pending`: the decision route lets the caller answer it themselves. */
function step(workItem: string, request: string) {
  return {
    kind: "human_step",
    id: request,
    what: "",
    where: { org: "acme", project_slug: "billing-api", work_item_id: workItem },
    since: "2026-11-05T09:40:00Z",
    decision: {
      method: "POST",
      path: `/work-items/${workItem}/decisions`,
      url: "",
    },
  };
}

/** Three waiting approvals of the purchasing demonstration, each addressed to its own group (#2399). */
function purchasing() {
  const ticket = (id: string, title: string, group: string) => ({
    id,
    project_slug: "billing-api",
    tracker_key: `acme/purchasing#${id}`,
    title,
    state: "waiting",
    pending_request: {
      id: `r-${id}`,
      work_item_id: id,
      kind: "approval",
      payload: { summary: `${title}?` },
      requested_at: "2026-11-05T09:40:00Z",
      assignee: { user: null, group, reassigned: false },
    },
  });
  workItems.mockResolvedValue({
    items: [
      ticket("w-committee", "Committee approval", "purchasing-committee"),
      ticket("w-supplier", "Supplier review", "supplier-data"),
      ticket("w-route", "Route confirmation", "buyers"),
    ],
    meta: { has_more: false },
  });
  mount("billing-api");
}

describe("the inbox lists what is addressed to the person (#2399)", () => {
  it("offers to decide only the tickets the API lists as theirs, and says the API checks the rest", async () => {
    myPending.mockResolvedValue({
      items: [step("w-supplier", "r-w-supplier")],
    });
    purchasing();
    const rows = await list();
    expect(within(rows).getByText("Supplier review")).toBeInTheDocument();
    expect(within(rows).queryByText("Committee approval")).toBeNull();
    expect(within(rows).queryByText("Route confirmation")).toBeNull();
    // The ticket comes first, the project's action after it.
    expect(
      within(screen.getByTestId("waiting-w-supplier")).getAllByRole("button", {
        name: "Approve",
      }),
    ).toHaveLength(1);
    expect(
      screen.getByRole("tab", { name: "Addressed to you (2)" }),
    ).toHaveAttribute("aria-selected", "true");
    expect(screen.queryByText(/Groups are not checked/)).toBeNull();
    expect(
      screen.getAllByText(
        /the API refuses one from anyone the request does not name/,
      ).length,
    ).toBeGreaterThan(0);
  });

  it("lists the others only behind the explicit tab, with whom they are addressed to and no gesture", async () => {
    myPending.mockResolvedValue({
      items: [step("w-supplier", "r-w-supplier")],
    });
    purchasing();
    await list();
    fireEvent.click(
      screen.getByRole("tab", { name: "Addressed to others (2)" }),
    );
    const rows = await list();
    expect(within(rows).getByText("Committee approval")).toBeInTheDocument();
    expect(within(rows).getByText("Route confirmation")).toBeInTheDocument();
    expect(within(rows).queryByText("Supplier review")).toBeNull();
    expect(within(detail()).queryByRole("button")).toBeNull();
    expect(screen.getByTestId("addressed-w-committee")).toHaveTextContent(
      "Addressed to the group purchasing-committee.",
    );
    fireEvent.click(screen.getByTestId("entry-ticket:w-route:r-w-route"));
    expect(within(detail()).queryByRole("button")).toBeNull();
    expect(screen.getByTestId("addressed-w-route")).toHaveTextContent(
      "Addressed to the group buyers.",
    );
    expect(screen.getByTestId("others-note")).toHaveTextContent(
      "override is audited",
    );
  });

  it("offers no decision at all when what is addressed to the person cannot be read", async () => {
    myPending.mockRejectedValue(new Error("the session expired"));
    purchasing();
    expect(
      await screen.findByText(/could not be read, so no ticket is offered/),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
    fireEvent.click(
      screen.getByRole("tab", { name: "Addressed to others (3)" }),
    );
    await list();
    expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
  });
});

/** Four tickets of one project, all addressed to the person: one of each need a ticket can have. */
function fourNeeds() {
  const ticket = (
    id: string,
    title: string,
    kind: string,
    payload: Record<string, unknown>,
  ) => ({
    id,
    project_slug: "billing-api",
    tracker_key: `acme/billing-api#${id}`,
    title,
    state: "waiting",
    pending_request: {
      id: `r-${id}`,
      work_item_id: id,
      kind,
      payload,
      requested_at: "2026-11-05T09:40:00Z",
    },
  });
  workItems.mockResolvedValue({
    items: [
      ticket("w-blocked", "Joiner access", "approval", {
        question:
          "The stage `t-explain` cannot start: the knowledge base `infra-docs` does not exist. Fix the configuration, then replay the stage.",
        reason: "configuration",
      }),
      ticket("w-spec", "Export invoices as PDF", "approval", {
        summary: "Approval of the specification requested",
      }),
      ticket("w-question", "Legacy logins", "question", {
        question: "Which tenants still sign in with a legacy UPN?",
      }),
      ticket("w-task", "Badge for Léa", "task", {
        instructions: "Order the badge at the front desk.",
      }),
    ],
    meta: { has_more: false },
  });
  myPending.mockResolvedValue({
    items: ["w-blocked", "w-spec", "w-question", "w-task"].map((id) =>
      step(id, `r-${id}`),
    ),
  });
  mount("billing-api");
}

describe("the inbox classes what waits by what is expected of the person (redesign of 2026-12-02)", () => {
  it("says a stage blocked on its configuration is to fix, not to approve", async () => {
    fourNeeds();
    await list();
    const blocked = screen.getByTestId("waiting-w-blocked");
    expect(within(blocked).getByText("To fix")).toBeInTheDocument();
    expect(
      within(blocked).getByText("A stage is blocked by its configuration"),
    ).toBeInTheDocument();
    expect(blocked).toHaveTextContent("`infra-docs` does not exist");
  });

  it("counts each need, and its filter keeps only those, until everything is shown again", async () => {
    fourNeeds();
    await list();
    expect(screen.getByTestId("need-all")).toHaveTextContent("All5");
    expect(screen.getByTestId("need-fix")).toHaveTextContent("1");
    expect(screen.getByTestId("need-decide")).toHaveTextContent("2");
    expect(screen.getByTestId("need-answer")).toHaveTextContent("1");
    expect(screen.getByTestId("need-do")).toHaveTextContent("1");
    // Nothing to acknowledge: no filter for it.
    expect(screen.queryByTestId("need-acknowledge")).toBeNull();
    fireEvent.click(screen.getByTestId("need-answer"));
    expect(screen.getByTestId("need-answer")).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    const rows = await list();
    expect(within(rows).getAllByRole("listitem")).toHaveLength(1);
    expect(screen.getByTestId("waiting-w-question")).toBeInTheDocument();
    fireEvent.click(screen.getByTestId("need-all"));
    expect(within(await list()).getAllByRole("listitem")).toHaveLength(5);
  });

  it("finds an entry by a search, and says so when nothing matches", async () => {
    fourNeeds();
    await list();
    const search = screen.getByRole("searchbox", { name: "Search the inbox" });
    fireEvent.change(search, { target: { value: "invoices" } });
    expect(within(await list()).getAllByRole("listitem")).toHaveLength(1);
    expect(screen.getByTestId("waiting-w-spec")).toBeInTheDocument();
    fireEvent.change(search, { target: { value: "nothing like this" } });
    expect(await screen.findByText("Nothing matches")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show everything" }));
    expect(within(await list()).getAllByRole("listitem")).toHaveLength(5);
    expect(search).toHaveValue("");
  });

  it("shows the entry chosen in the list, and J and K move through it from the keyboard", async () => {
    fourNeeds();
    await list();
    const first = screen.getByTestId("entry-ticket:w-blocked:r-w-blocked");
    expect(first).toHaveAttribute("aria-current", "true");
    fireEvent.keyDown(first, { key: "j" });
    const second = screen.getByTestId("entry-ticket:w-spec:r-w-spec");
    expect(second).toHaveAttribute("aria-current", "true");
    expect(second).toHaveFocus();
    expect(screen.getByTestId("waiting-w-spec")).toBeInTheDocument();
    fireEvent.keyDown(second, { key: "ArrowDown" });
    expect(screen.getByTestId("waiting-w-question")).toBeInTheDocument();
    fireEvent.keyDown(document.activeElement!, { key: "k" });
    expect(screen.getByTestId("waiting-w-spec")).toBeInTheDocument();
    // Ctrl+K belongs to the Ask field: the list leaves it alone.
    fireEvent.keyDown(document.activeElement!, { key: "k", ctrlKey: true });
    expect(screen.getByTestId("waiting-w-spec")).toBeInTheDocument();
    fireEvent.click(screen.getByTestId("entry-ticket:w-task:r-w-task"));
    expect(first).not.toHaveAttribute("aria-current");
  });

  it("offers a task's whole form in the detail, where a row had only a link", async () => {
    fourNeeds();
    await list();
    fireEvent.click(screen.getByTestId("entry-ticket:w-task:r-w-task"));
    const task = screen.getByTestId("waiting-w-task");
    expect(task).toHaveTextContent("Order the badge at the front desk.");
    expect(
      within(task).getByRole("button", { name: "Done" }),
    ).toBeInTheDocument();
    expect(
      within(task).getByRole("link", { name: "Open the ticket" }),
    ).toHaveAttribute("href", "/p/billing-api/items/w-task");
  });

  it("counts what is overdue in the header", async () => {
    workItems.mockResolvedValue({
      items: [
        {
          id: "w-late",
          project_slug: "billing-api",
          tracker_key: "acme/billing-api#1",
          title: "Late approval",
          state: "waiting",
          pending_request: {
            id: "r-w-late",
            work_item_id: "w-late",
            kind: "approval",
            payload: {},
            requested_at: "2026-11-01T09:40:00Z",
            due_at: "2026-11-02T09:40:00Z",
          },
        },
      ],
      meta: { has_more: false },
    });
    myPending.mockResolvedValue({ items: [step("w-late", "r-w-late")] });
    mount("billing-api");
    await list();
    await waitFor(() =>
      expect(screen.getByTestId("inbox-summary")).toHaveTextContent(
        "2 waiting for you · 1 overdue",
      ),
    );
    expect(
      screen.getByTestId("entry-ticket:w-late:r-w-late"),
    ).toHaveTextContent(/To decide · approval\s*overdue/);
  });
});

describe("while what is addressed to the person is still read (#2399)", () => {
  it("lists the actions at once, and no ticket as someone else's until it knows", async () => {
    myPending.mockReturnValue(new Promise(() => {}));
    purchasing();
    const rows = await list();
    expect(
      within(rows).getByText("Open a billing account"),
    ).toBeInTheDocument();
    expect(within(rows).queryByText("Supplier review")).toBeNull();
    expect(screen.getByTestId("tickets-reading")).toBeInTheDocument();
    expect(
      screen.getByRole("tab", { name: "Addressed to others (0)" }),
    ).toBeInTheDocument();
  });
});

describe("deciding from the keyboard, and the chosen entry in the address", () => {
  it("A approves the chosen approval, and nothing a person must fix or fill in", async () => {
    decide.mockReset().mockResolvedValue({});
    fourNeeds();
    await list();
    const spec = screen.getByTestId("entry-ticket:w-spec:r-w-spec");
    fireEvent.click(spec);
    fireEvent.keyDown(spec, { key: "a" });
    await waitFor(() =>
      expect(decide).toHaveBeenCalledWith("w-spec", { kind: "approve" }),
    );
    const blocked = screen.getByTestId("entry-ticket:w-blocked:r-w-blocked");
    fireEvent.click(blocked);
    fireEvent.keyDown(blocked, { key: "a" });
    const task = screen.getByTestId("entry-ticket:w-task:r-w-task");
    fireEvent.click(task);
    fireEvent.keyDown(task, { key: "a" });
    expect(decide).toHaveBeenCalledTimes(1);
  });

  it("A decides nothing among what is addressed to others", async () => {
    decide.mockReset().mockResolvedValue({});
    myPending.mockResolvedValue({ items: [] });
    purchasing();
    await list();
    fireEvent.click(screen.getByRole("tab", { name: /Addressed to others/ }));
    fireEvent.keyDown(
      await screen.findByTestId("entry-ticket:w-committee:r-w-committee"),
      { key: "a" },
    );
    expect(decide).not.toHaveBeenCalled();
  });

  it("shows the API's refusal of a keyboard approval", async () => {
    decide
      .mockReset()
      .mockRejectedValue(new Error("the request is addressed to buyers"));
    fourNeeds();
    await list();
    const spec = screen.getByTestId("entry-ticket:w-spec:r-w-spec");
    fireEvent.click(spec);
    fireEvent.keyDown(spec, { key: "a" });
    expect(
      await screen.findByText("the request is addressed to buyers"),
    ).toBeInTheDocument();
  });

  it("R goes to the decision's first field: the reason, the answer", async () => {
    fourNeeds();
    await list();
    const spec = screen.getByTestId("entry-ticket:w-spec:r-w-spec");
    fireEvent.click(spec);
    fireEvent.keyDown(spec, { key: "r" });
    expect(document.activeElement).toHaveAttribute(
      "placeholder",
      "Reason (if sent back)",
    );
    const question = screen.getByTestId("entry-ticket:w-question:r-w-question");
    fireEvent.click(question);
    fireEvent.keyDown(question, { key: "r" });
    expect(
      within(screen.getByTestId("waiting-w-question")).getByRole("textbox"),
    ).toHaveFocus();
  });

  it("keeps the chosen entry in the address, and opens on the one it names", async () => {
    fourNeeds();
    await list();
    fireEvent.click(screen.getByTestId("entry-ticket:w-task:r-w-task"));
    expect(new URLSearchParams(window.location.search).get("item")).toBe(
      "ticket:w-task:r-w-task",
    );
  });

  it("opens on the entry the address names", async () => {
    window.history.replaceState(
      null,
      "",
      "/inbox?item=ticket%3Aw-question%3Ar-w-question",
    );
    fourNeeds();
    await list();
    expect(screen.getByTestId("waiting-w-question")).toBeInTheDocument();
    expect(
      screen.getByTestId("entry-ticket:w-question:r-w-question"),
    ).toHaveAttribute("aria-current", "true");
  });
});

describe("a long inbox", () => {
  it("renders a hundred rows at a time, and the keyboard goes past them", async () => {
    const ids = Array.from({ length: 130 }, (_, i) => `w${i}`);
    workItems.mockResolvedValue({
      items: ids.map((id) => ({
        id,
        project_slug: "billing-api",
        tracker_key: `acme/billing-api#${id}`,
        title: `Ticket ${id}`,
        state: "waiting",
        pending_request: {
          id: `r-${id}`,
          work_item_id: id,
          kind: "approval",
          payload: {},
          requested_at: "2026-11-05T09:40:00Z",
        },
      })),
      meta: { has_more: false },
    });
    myPending.mockResolvedValue({
      items: ids.map((id) => step(id, `r-${id}`)),
    });
    mount("billing-api");
    // 130 tickets and the project's action.
    expect(within(await list()).getAllByRole("listitem")).toHaveLength(100);
    const last = screen.getByTestId("entry-ticket:w99:r-w99");
    fireEvent.click(last);
    fireEvent.keyDown(last, { key: "j" });
    const next = await screen.findByTestId("entry-ticket:w100:r-w100");
    expect(next).toHaveFocus();
    expect(next).toHaveAttribute("aria-current", "true");
    fireEvent.click(screen.getByRole("button", { name: "Show 30 more" }));
    expect(within(await list()).getAllByRole("listitem")).toHaveLength(131);
    expect(
      screen.queryByRole("button", { name: /^Show \d+ more$/ }),
    ).toBeNull();
  });
});

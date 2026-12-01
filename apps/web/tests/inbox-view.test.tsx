import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { InboxView } from "@/components/inbox-view";

vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme" }) }));
const workItems = vi.hoisted(() => vi.fn());
const myPending = vi.hoisted(() => vi.fn());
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

function view(project?: string) {
  workItems.mockResolvedValue({ items: [], meta: { has_more: false } });
  myPending.mockResolvedValue({ items: [] });
  render(
    <QueryClientProvider client={new QueryClient()}>
      <InboxView project={project} heading="h2" />
    </QueryClientProvider>,
  );
}

describe("the project's inbox (S39-04)", () => {
  it("lists the project's action and not another project's, and links to the organisation's inbox", async () => {
    view("billing-api");
    expect(
      await screen.findByText("Open a billing account"),
    ).toBeInTheDocument();
    expect(screen.queryByText("Order a checkout laptop")).toBeNull();
    expect(
      screen.getByRole("link", { name: /whole organisation/ }),
    ).toHaveAttribute("href", "/inbox");
  });

  it("reads the tickets of that project only", async () => {
    workItems.mockClear();
    view("billing-api");
    await screen.findByText("Open a billing account");
    expect(workItems.mock.calls.map((c) => c[0])).toEqual(["billing-api"]);
  });

  it("without a project, lists everything and has no link to itself", async () => {
    view();
    expect(
      await screen.findByText("Order a checkout laptop"),
    ).toBeInTheDocument();
    expect(screen.getByText("Open a billing account")).toBeInTheDocument();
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
    render(
      <QueryClientProvider client={new QueryClient()}>
        <InboxView project="billing-api" heading="h2" />
      </QueryClientProvider>,
    );
    const row = await screen.findByTestId("waiting-w9");
    expect(row).toHaveTextContent("Imported");
    expect(screen.getByTestId("imported-decision-w9")).toHaveTextContent(
      "nothing follows from it",
    );
    expect(screen.getByTestId("imported-badge")).toHaveAttribute(
      "title",
      expect.stringContaining("demonstration history"),
    );
  });
});

describe("an imported governed action in the inbox (ADR 0216, point 14)", () => {
  it("carries the badge beside its status, and a live one does not", async () => {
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
    const imported = (
      await screen.findByText("Record the warranty decision")
    ).closest("li");
    const live = screen.getByText("Open a billing account").closest("li");
    expect(imported).toHaveTextContent("Imported");
    expect(live).not.toHaveTextContent("Imported");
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
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <InboxView project="billing-api" heading="h2" />
    </QueryClientProvider>,
  );
}

describe("the inbox lists what is addressed to the person (#2399)", () => {
  it("offers to decide only the tickets the API lists as theirs, and says the API checks the rest", async () => {
    myPending.mockResolvedValue({
      items: [step("w-supplier", "r-w-supplier")],
    });
    purchasing();
    const mine = await screen.findByTestId("waiting-tickets");
    expect(within(mine).getByText("Supplier review")).toBeInTheDocument();
    expect(within(mine).queryByText("Committee approval")).toBeNull();
    expect(within(mine).queryByText("Route confirmation")).toBeNull();
    expect(
      within(mine).getAllByRole("button", { name: "Approve" }),
    ).toHaveLength(1);
    expect(
      screen.getByRole("tab", { name: "Addressed to you (1)" }),
    ).toHaveAttribute("aria-selected", "true");
    expect(screen.queryByText(/Groups are not checked/)).toBeNull();
    expect(
      screen.getAllByText(
        /the API refuses one from anyone the request does not name/,
      ).length,
    ).toBeGreaterThan(0);
  });

  it("lists the others only behind the explicit filter, with whom they are addressed to and no gesture", async () => {
    myPending.mockResolvedValue({
      items: [step("w-supplier", "r-w-supplier")],
    });
    purchasing();
    await screen.findByTestId("waiting-tickets");
    fireEvent.click(
      screen.getByRole("tab", { name: "Addressed to others (2)" }),
    );
    const others = await screen.findByTestId("others-tickets");
    expect(within(others).getByText("Committee approval")).toBeInTheDocument();
    expect(within(others).getByText("Route confirmation")).toBeInTheDocument();
    expect(within(others).queryByText("Supplier review")).toBeNull();
    expect(within(others).queryByRole("button")).toBeNull();
    expect(screen.getByTestId("addressed-w-committee")).toHaveTextContent(
      "Addressed to the group purchasing-committee.",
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
    expect(
      screen.getByRole("tab", { name: "Addressed to others (3)" }),
    ).toBeInTheDocument();
  });
});

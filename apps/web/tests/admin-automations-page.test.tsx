// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import AskReachPage from "@/app/admin/ask/page";
import AdminAutomationsPage from "@/app/admin/automations/page";
import { ApiError, api } from "@/lib/api";

const session = vi.hoisted(() => ({ automations: "on" }));
vi.mock("@/lib/session", () => ({
  useSession: () => ({
    org: "northwind",
    orgs: [{ slug: "northwind", name: "Northwind", automations: session.automations }],
    me: { memberships: [{ org: "northwind", project_slug: null, role: "org_admin" }] },
  }),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => "/admin" }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      askKnowledge: vi.fn(),
      askConnectors: vi.fn(),
      automationGrants: vi.fn(),
      setAskConnectorScheduledReads: vi.fn(),
      orgAutomations: vi.fn(),
      suspendOrgAutomation: vi.fn(),
      resumeOrgAutomation: vi.fn(),
      toolOffers: vi.fn(),
    },
  };
});

function show(page: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{page}</QueryClientProvider>);
}

const connector = (over: Record<string, unknown> = {}) => ({
  name: "figures",
  title: "Figures",
  identity: "user_exchange",
  availability: "all_projects",
  offered: true,
  read_operations: 12,
  offered_operations: 12,
  left_out: [],
  user_groups: ["finance"],
  scheduled_reads: true,
  forbidden_reads: 2,
  ...over,
});
const connectors = (over: Record<string, unknown> = {}) => ({
  tool_cap: 96,
  can_change: true,
  ask_installation: "ask",
  items: [connector(), connector({ name: "people", title: "People", offered: false })],
  ...over,
});

const automation = (over: Record<string, unknown> = {}) => ({
  id: "a1",
  owner: { id: "u1", email: "ada@example.com", display_name: "Ada" },
  cron: "0 7 * * 1",
  timezone: "Europe/Paris",
  state: "on",
  suspended: null,
  reads: [{ connector: "figures", operations: ["list_figures", "get_figure"], identity: "person" }],
  refused_reads: [],
  writes: [{ connector: "people", operations: ["send_note"] }],
  agreement: "active",
  agreement_ends_at: "2027-03-01T00:00:00Z",
  next_run_at: "2026-12-28T06:00:00Z",
  last_run_at: "2026-12-21T06:00:00Z",
  last_run_state: "failed",
  ...over,
});
const page = (items: unknown[], next: string | null = null) => ({
  items,
  meta: { has_more: next !== null, next_cursor: next },
});

const forbidden = () => new ApiError(403, { title: "Forbidden" });

beforeEach(() => {
  vi.resetAllMocks();
  session.automations = "on";
  vi.mocked(api.askKnowledge).mockResolvedValue({ max_bases_per_search: 8, bases: [] } as never);
  vi.mocked(api.automationGrants).mockResolvedValue({ items: [], grantable: [] } as never);
  vi.mocked(api.askConnectors).mockResolvedValue(connectors() as never);
  vi.mocked(api.orgAutomations).mockResolvedValue(page([automation()]) as never);
  vi.mocked(api.toolOffers).mockResolvedValue({ items: [] } as never);
});

/** The organisation's automations have their own page of the administration, apart from what Ask can read. */
describe("the Automations page of the administration", () => {
  it("says both ways to a connector, and holds the setting, both families and the list", async () => {
    show(<AdminAutomationsPage />);
    expect(screen.getByTestId("automations-reach")).toHaveTextContent("In the member’s name");
    expect(screen.getByTestId("automations-reach")).toHaveTextContent("In the connector’s own identity");
    expect(screen.getByTestId("automations-reach")).not.toHaveTextContent("nothing runs");
    expect(screen.getByTestId("org-automations")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Read in the member’s name" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Read in the connector’s own identity" })).toBeTruthy();
    expect(await screen.findByTestId("automation-grants")).toBeTruthy();
    expect(await screen.findByTestId("org-automation-a1")).toBeTruthy();
  });

  it("says that nothing runs while automations are off, and still shows everything", async () => {
    session.automations = "off";
    show(<AdminAutomationsPage />);
    expect(screen.getByTestId("automations-reach")).toHaveTextContent("nothing runs");
    const row = await screen.findByTestId("org-automation-a1");
    expect(row).toHaveTextContent("None: automations are off");
    expect(await screen.findByTestId("person-reads-figures")).toBeTruthy();
  });

  it("is no longer part of the Ask page", async () => {
    show(<AskReachPage />);
    await screen.findByTestId("ask-reach");
    expect(screen.queryByTestId("org-automations")).toBeNull();
    expect(screen.queryByTestId("automation-grants")).toBeNull();
  });

  it("the Ask page says that opening a connector opens it to automations", async () => {
    show(<AskReachPage />);
    const note = await screen.findByTestId("ask-sources-automations");
    expect(note).toHaveTextContent("lets members’ automations read it");
    expect(within(note).getByRole("link")).toHaveAttribute("href", "/admin/automations");
  });
});

describe("the connectors read in the member's name", () => {
  it("lists the opened ones only, with their reads, forbidden reads and groups", async () => {
    show(<AdminAutomationsPage />);
    const row = await screen.findByTestId("person-reads-figures");
    expect(row).toHaveTextContent("12 reads · Only members of: finance");
    expect(row).toHaveTextContent("2 reads are forbidden by policy");
    expect(screen.queryByTestId("person-reads-people")).toBeNull();
    expect(screen.getByRole("link", { name: "Open or close a connector in Ask" })).toHaveAttribute("href", "/admin/ask");
    expect(screen.getByRole("switch", { name: "Scheduled automations may read Figures" })).toBeChecked();
  });

  it("asks before turning the switch off, and sends nothing on Cancel", async () => {
    vi.mocked(api.setAskConnectorScheduledReads).mockResolvedValue(connector() as never);
    show(<AdminAutomationsPage />);
    fireEvent.click(await screen.findByRole("switch"));
    const dialog = screen.getByRole("dialog", { name: "Stop scheduled reads of Figures?" });
    expect(dialog).toHaveTextContent("stop at their next run, and their owners are told");
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(api.setAskConnectorScheduledReads).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("switch"));
    fireEvent.click(within(dialog).getByRole("button", { name: "Stop scheduled reads" }));
    await waitFor(() =>
      expect(api.setAskConnectorScheduledReads).toHaveBeenCalledWith("northwind", "figures", false),
    );
  });

  it("turns it on without asking", async () => {
    vi.mocked(api.askConnectors).mockResolvedValue(
      connectors({ items: [connector({ scheduled_reads: false })] }) as never,
    );
    vi.mocked(api.setAskConnectorScheduledReads).mockResolvedValue(connector() as never);
    show(<AdminAutomationsPage />);
    const toggle = await screen.findByRole("switch");
    expect(toggle).not.toBeChecked();
    fireEvent.click(toggle);
    await waitFor(() => expect(api.setAskConnectorScheduledReads).toHaveBeenCalledWith("northwind", "figures", true));
  });

  it("disables the switch for a reader who may not change it", async () => {
    vi.mocked(api.askConnectors).mockResolvedValue(connectors({ can_change: false }) as never);
    show(<AdminAutomationsPage />);
    expect(await screen.findByRole("switch")).toBeDisabled();
    expect(screen.getByTestId("person-reads")).toHaveTextContent("You cannot change these switches");
  });

  it("says so when none is opened", async () => {
    vi.mocked(api.askConnectors).mockResolvedValue(connectors({ items: [] }) as never);
    show(<AdminAutomationsPage />);
    expect(await screen.findByText(/No connector is opened to Ask/)).toBeTruthy();
  });
});

describe("the scheduled automations", () => {
  it("says who, when, what, the agreement and the runs, and that no name is shown", async () => {
    show(<AdminAutomationsPage />);
    const row = await screen.findByTestId("org-automation-a1");
    expect(row).toHaveTextContent("Ada");
    expect(row).toHaveTextContent("Every Monday at 7:00 (Europe/Paris)");
    expect(row).toHaveTextContent("Reads (2), in the member’s name");
    expect(row).toHaveTextContent("Proposed writes (1)");
    expect(row).toHaveTextContent("Given, until");
    expect(row).toHaveTextContent("Monday 28 December");
    expect(row).toHaveTextContent("Failed, ");
    expect(row).toHaveTextContent("On");
    expect(within(row).queryByTestId("org-automation-refused")).toBeNull();
    expect(screen.getByTestId("org-scheduled-automations")).toHaveTextContent("Its name is not shown");
  });

  it("warns about the reads a schedule cannot make", async () => {
    vi.mocked(api.orgAutomations).mockResolvedValue(
      page([
        automation({
          refused_reads: [
            { connector: "figures", operation: "get_figure", code: "forbidden_by_policy", sentence: "x" },
          ],
        }),
      ]) as never,
    );
    show(<AdminAutomationsPage />);
    expect(await screen.findByTestId("org-automation-refused")).toHaveTextContent(
      "figures · get_figure: forbidden by policy",
    );
  });

  it("suspends only with a reason, which its owner reads", async () => {
    vi.mocked(api.suspendOrgAutomation).mockResolvedValue(automation() as never);
    show(<AdminAutomationsPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Suspend the automation of Ada" }));
    const dialog = screen.getByRole("dialog", { name: "Suspend this automation of Ada?" });
    const confirm = within(dialog).getByRole("button", { name: "Suspend" });
    expect(confirm).toBeDisabled();
    const field = within(dialog).getByLabelText("Reason (required): its owner reads it");
    fireEvent.change(field, { target: { value: "   " } });
    expect(confirm).toBeDisabled();
    fireEvent.change(field, { target: { value: " Too many reads " } });
    fireEvent.click(confirm);
    await waitFor(() =>
      expect(api.suspendOrgAutomation).toHaveBeenCalledWith("northwind", "a1", "Too many reads"),
    );
    await waitFor(() => expect(api.orgAutomations).toHaveBeenCalledTimes(2));
  });

  it("shows a suspension's reason, date and author, and resumes it", async () => {
    vi.mocked(api.orgAutomations).mockResolvedValue(
      page([
        automation({
          state: "suspended",
          next_run_at: null,
          suspended: { at: "2026-12-20T10:00:00Z", reason: "Too many reads", by: "boss@example.com" },
        }),
      ]) as never,
    );
    vi.mocked(api.resumeOrgAutomation).mockResolvedValue(automation() as never);
    show(<AdminAutomationsPage />);
    const note = await screen.findByTestId("org-automation-suspension");
    expect(note).toHaveTextContent("Suspended on 20/12/2026");
    expect(note).toHaveTextContent("by boss@example.com: Too many reads");
    expect(screen.queryByRole("button", { name: "Suspend the automation of Ada" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Resume the automation of Ada" }));
    await waitFor(() => expect(api.resumeOrgAutomation).toHaveBeenCalledWith("northwind", "a1"));
  });

  it("says when a resume is refused", async () => {
    vi.mocked(api.orgAutomations).mockResolvedValue(page([automation({ state: "suspended" })]) as never);
    vi.mocked(api.resumeOrgAutomation).mockRejectedValue(new ApiError(500, { title: "boom" }));
    show(<AdminAutomationsPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Resume the automation of Ada" }));
    expect(await screen.findByText(/was not resumed/)).toBeTruthy();
  });

  it("reads the next page on demand", async () => {
    vi.mocked(api.orgAutomations)
      .mockResolvedValueOnce(page([automation()], "c2") as never)
      .mockResolvedValueOnce(page([automation({ id: "a2" })]) as never);
    show(<AdminAutomationsPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Show more" }));
    expect(await screen.findByTestId("org-automation-a2")).toBeTruthy();
    expect(api.orgAutomations).toHaveBeenLastCalledWith("northwind", "c2");
    expect(screen.queryByRole("button", { name: "Show more" })).toBeNull();
  });

  it("says that it is loading, then that none is scheduled", async () => {
    vi.mocked(api.orgAutomations).mockResolvedValue(page([]) as never);
    show(<AdminAutomationsPage />);
    expect(screen.getByText("Reading the scheduled automations…")).toBeTruthy();
    expect(await screen.findByText("No automation is scheduled.")).toBeTruthy();
  });

  it("says that only an administrator sees them (403), for the connectors too", async () => {
    vi.mocked(api.orgAutomations).mockRejectedValue(forbidden());
    vi.mocked(api.askConnectors).mockRejectedValue(forbidden());
    show(<AdminAutomationsPage />);
    expect(await screen.findByText(/Only an administrator of the organisation sees the scheduled/)).toBeTruthy();
    expect(await screen.findByText(/Only an administrator of the organisation sees these/)).toBeTruthy();
    expect(screen.queryByText("The scheduled automations could not be read.")).toBeNull();
    expect(screen.queryByText(/The connectors could not be read/)).toBeNull();
  });

  it("offers to try again when the list cannot be read", async () => {
    vi.mocked(api.orgAutomations)
      .mockRejectedValueOnce(new ApiError(500, { title: "boom" }))
      .mockResolvedValueOnce(page([automation()]) as never);
    show(<AdminAutomationsPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Try again" }));
    expect(await screen.findByTestId("org-automation-a1")).toBeTruthy();
  });
});

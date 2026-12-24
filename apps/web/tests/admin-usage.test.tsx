// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { UsagePage } from "@/components/admin/usage";
import { api, ApiError } from "@/lib/api";
import { LOCALE_KEY, translate } from "@/lib/i18n";
import { en } from "@/lib/i18n/en";
import { fr } from "@/lib/i18n/fr";
import type { PlatformUsage, UsageFigures, UsageMonth, UsageReport } from "@/lib/types";

/** The usage page of the administration (ADR 0383): what it says of a month, and what it refuses to pretend. */
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme", me: null }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, orgUsage: vi.fn(), platformUsage: vi.fn(), platformIdentity: vi.fn() } };
});

const NOTHING = { finding: 0, digest: 0, person: 0, automation: 0, derived: 0, other: 0 };

const figures = (changes: Partial<UsageFigures> = {}): UsageFigures => ({
  active_people: 14,
  active_by_door: { console: 3, embed: 0, cli: 3, editor: 0, code_session: 2, api: 1, mcp: 3 },
  departments: { minimum: 5, shown: [{ department: "Engineering", people: 9 }, { department: null, people: 5 }], other: 0, other_withheld: false },
  peak_agents: 7,
  peak_agents_at: "2026-11-12T09:30:00Z",
  agent_hours: 1204.5,
  resumed_runs: 0,
  work: {
    delivered: { ...NOTHING, finding: 20, person: 11 },
    declined: { ...NOTHING, finding: 4 },
    cancelled: { ...NOTHING, automation: 2 },
  },
  spend_usd: 312.4,
  ...changes,
});

const NEXT: Record<string, string> = { "2026-08": "2026-09-01", "2026-09": "2026-10-01", "2026-10": "2026-11-01", "2026-11": "2026-12-01", "2026-12": "2027-01-01" };
const month = (name: string, state: UsageMonth["state"], changes: Partial<UsageMonth> = {}): UsageMonth => ({
  month: name,
  start: `${name}-01`,
  end: NEXT[name]!,
  state,
  recorded_from: state === "unknown" ? null : `${name}-01T00:00:00Z`,
  people_partial: false,
  closed_at: null,
  figures: state === "unknown" ? null : figures(),
  ...changes,
});

const acme: UsageReport = {
  org: "acme",
  name: "Acme",
  read_at: "2026-12-20T12:00:00Z",
  months: [
    month("2026-08", "unknown"),
    month("2026-09", "unknown"),
    month("2026-10", "closed", {
      recorded_from: "2026-10-14T08:00:00Z",
      people_partial: true,
      figures: figures({ active_people: 3, departments: { minimum: 5, shown: [], other: null, other_withheld: true } }),
    }),
    month("2026-11", "closed"),
    month("2026-12", "open", { figures: figures({ active_people: 8, peak_agents: 4, agent_hours: 90, resumed_runs: 2 }) }),
  ],
};

function show(props: Partial<Parameters<typeof UsagePage>[0]> = {}) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <UsagePage platform={false} organisation={null} {...props} />
    </QueryClientProvider>,
  );
}

const forbidden = () => new ApiError(403, { title: "Forbidden", detail: "no" });
const cellsOf = (row: HTMLElement) => within(row).getAllByRole("cell").map((cell) => cell.textContent);

describe("the usage of an organisation", () => {
  beforeEach(() => {
    vi.mocked(api.orgUsage).mockReset().mockResolvedValue(acme);
    vi.mocked(api.platformUsage).mockReset();
    vi.mocked(api.platformIdentity).mockReset().mockRejectedValue(forbidden());
  });
  afterEach(() => window.localStorage.clear());

  it("puts the month so far beside the last finished one", async () => {
    show();
    const open = await screen.findByTestId("usage-open");
    expect(within(open).getByText("December 2026")).toBeInTheDocument();
    expect(within(open).getByText("So far")).toBeInTheDocument();
    expect(within(open).getByText("8")).toBeInTheDocument();
    const closed = screen.getByTestId("usage-closed");
    expect(within(closed).getByText("November 2026")).toBeInTheDocument();
    expect(within(closed).getByText("14")).toBeInTheDocument();
    expect(within(closed).getByText("7")).toBeInTheDocument();
    expect(within(closed).getByText("First reached 12 Nov 2026, 09:30 UTC")).toBeInTheDocument();
    expect(within(closed).getByText("1,204.5")).toBeInTheDocument();
    expect(within(closed).getByText("US$312.40")).toBeInTheDocument();
  });

  it("lists the months latest first and never shows a month nobody recorded as zero", async () => {
    show();
    const table = await screen.findByTestId("usage-months");
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows.map((row) => within(row).getByRole("rowheader").textContent)).toEqual([
      "December 2026 So far",
      "November 2026 ",
      "October 2026 Partial",
      "August 2026 – September 2026",
    ]);
    expect(cellsOf(rows[3]!)).toEqual(["Not recorded"]);
  });

  it("says of the last month that it has no figure when nothing was recorded then", async () => {
    vi.mocked(api.orgUsage).mockResolvedValue({ ...acme, months: [month("2026-11", "unknown"), month("2026-12", "open")] });
    show();
    const last = await screen.findByTestId("usage-unknown");
    expect(within(last).getByText(/there is no figure/)).toBeInTheDocument();
    expect(within(last).queryByText("0")).toBeNull();
  });

  it("says that an organisation did not exist, not that its activity was missed", async () => {
    const born = month("2026-12", "open", { recorded_from: "2026-12-03T10:00:00Z" });
    vi.mocked(api.orgUsage).mockResolvedValue({ ...acme, months: [month("2026-10", "unknown"), month("2026-11", "unknown"), born] });
    show();
    expect(within(await screen.findByTestId("usage-unknown")).getByText("The organisation did not exist yet.")).toBeInTheDocument();
    expect(cellsOf(screen.getByTestId("usage-unrecorded"))).toEqual(["The organisation did not exist yet."]);
    expect(within(screen.getByTestId("usage-open")).getByText("The organisation was created on 3 Dec 2026.")).toBeInTheDocument();
    expect(screen.queryByText("Partial")).toBeNull();
  });

  it("marks the peak and the hours as an upper bound when a run waited for a person", async () => {
    show();
    const open = await screen.findByTestId("usage-open");
    expect(within(open).getByText(/^2 runs waited .* upper bounds\.$/)).toBeInTheDocument();
    const [december, november] = within(screen.getByTestId("usage-months")).getAllByRole("row").slice(1);
    expect(cellsOf(december!)).toEqual(["8", "≤ 4", "12 Nov 2026, 09:30 UTC", "≤ 90", "US$312.40"]);
    expect(cellsOf(november!)).toEqual(["14", "7", "12 Nov 2026, 09:30 UTC", "1,204.5", "US$312.40"]);
    expect(within(screen.getByTestId("usage-closed")).queryByText(/upper bound/)).toBeNull();
  });

  it("says that a month over but not closed can still move", async () => {
    vi.mocked(api.orgUsage).mockResolvedValue({ ...acme, months: [month("2026-11", "closing"), month("2026-12", "open")] });
    show();
    expect(within(await screen.findByTestId("usage-closing")).getByText(/final two days after its end/)).toBeInTheDocument();
  });

  it("details the current month, then the one the reader chooses", async () => {
    show();
    const doors = await screen.findByTestId("usage-doors");
    expect(within(doors).getByText(/do not add up to the 8 active people\. Messages written in a chat channel are not counted\./)).toBeInTheDocument();
    expect(within(within(doors).getByRole("row", { name: /Embedded assistant/ })).getByText("0")).toBeInTheDocument();
    const departments = screen.getByTestId("usage-departments");
    expect(within(departments).getByRole("row", { name: /Engineering/ })).toHaveTextContent("9");
    expect(within(departments).getByRole("row", { name: /No department/ })).toHaveTextContent("5");
    expect(within(departments).queryByText(/withheld/)).toBeNull();
    const work = screen.getByTestId("usage-work");
    expect(cellsOf(within(work).getByRole("row", { name: /A finding/ }))).toEqual(["20", "4", "0"]);
    expect(cellsOf(screen.getByTestId("usage-work-total"))).toEqual(["31", "4", "2"]);

    fireEvent.change(screen.getByRole("combobox", { name: "Detail of a month" }), { target: { value: "2026-10" } });
    const detail = screen.getByTestId("usage-detail");
    expect(within(detail).queryByText(/runs waited/)).toBeNull();
    expect(within(detail).getByText(/People are recorded since 14 Oct 2026/)).toBeInTheDocument();
    // Three people in small departments: a count under the minimum would name them.
    expect(within(detail).getByText(/fewer than 5 together: their count is withheld/)).toBeInTheDocument();
    expect(within(screen.getByTestId("usage-departments")).queryByRole("row")).toBeNull();
  });

  it("puts the smaller departments together when there are enough people in them", async () => {
    const departments = { minimum: 5, shown: [{ department: "Engineering", people: 8 }], other: 6, other_withheld: false };
    vi.mocked(api.orgUsage).mockResolvedValue({ ...acme, months: [month("2026-12", "open", { figures: figures({ departments }) })] });
    show();
    expect(await screen.findByRole("row", { name: /Smaller departments, together/ })).toHaveTextContent("6");
  });

  it("reads and downloads the period the reader chose", async () => {
    show();
    await screen.findByTestId("usage-months");
    expect(screen.getByRole("link", { name: "Download CSV" })).toHaveAttribute("href", expect.stringMatching(/\/orgs\/acme\/usage\.csv\?months=12$/));
    fireEvent.change(screen.getByRole("combobox", { name: "Period" }), { target: { value: "36" } });
    await screen.findByTestId("usage-months");
    expect(api.orgUsage).toHaveBeenLastCalledWith("acme", 36);
    expect(screen.getByRole("link", { name: "Download CSV" })).toHaveAttribute("href", expect.stringMatching(/\/orgs\/acme\/usage\.csv\?months=36$/));
  });

  it("tells a member who is not an administrator why there is nothing to read", async () => {
    vi.mocked(api.orgUsage).mockRejectedValue(forbidden());
    show();
    expect(await screen.findByText("Only an administrator of this organisation can read its usage.")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Download CSV" })).toBeNull();
  });

  it("offers to try again after a failure, and then shows the report", async () => {
    vi.mocked(api.orgUsage).mockRejectedValueOnce(new ApiError(503, { title: "Unavailable", detail: "try later" }));
    show();
    fireEvent.click(await screen.findByRole("button", { name: /again|retry/i }));
    expect(await screen.findByTestId("usage-months")).toBeInTheDocument();
  });

  it("reads in French", async () => {
    window.localStorage.setItem(LOCALE_KEY, "fr");
    show();
    const open = await screen.findByTestId("usage-open");
    for (const key of ["admin.usage.state.open", "admin.usage.people", "admin.usage.hours"] as const) {
      expect(fr[key]).not.toBe(en[key]);
      expect(within(open).getByText(translate("fr", key))).toBeInTheDocument();
    }
    expect(within(open).getByText(translate("fr", "admin.usage.boundMany", { n: 2 }))).toBeInTheDocument();
    expect(cellsOf(screen.getByTestId("usage-unrecorded"))).toEqual([translate("fr", "admin.usage.state.unknown")]);
  });
});

describe("the usage of every organisation", () => {
  const harbour: UsageReport = {
    ...acme,
    org: "harbour-labs",
    name: "Harbour Labs",
    months: acme.months.map((line) =>
      line.month === "2026-12" ? month("2026-12", "open", { recorded_from: "2026-12-03T10:00:00Z", figures: figures({ active_people: 2 }) }) : month(line.month, "unknown"),
    ),
  };
  const everything: PlatformUsage = { read_at: acme.read_at, organisations: [acme, harbour] };

  beforeEach(() => {
    vi.mocked(api.orgUsage).mockReset().mockResolvedValue(acme);
    vi.mocked(api.platformUsage).mockReset().mockResolvedValue(everything);
    vi.mocked(api.platformIdentity).mockReset().mockResolvedValue({} as Awaited<ReturnType<typeof api.platformIdentity>>);
  });

  it("is a tab only a platform administrator sees", async () => {
    const { unmount } = show();
    expect(await screen.findByRole("link", { name: "Every organisation" })).toHaveAttribute("href", "/admin/usage?scope=platform");
    unmount();
    vi.mocked(api.platformIdentity).mockRejectedValue(forbidden());
    show();
    await screen.findByTestId("usage-months");
    expect(screen.queryByRole("link", { name: "Every organisation" })).toBeNull();
  });

  it("compares the organisations in one month, without adding them up", async () => {
    show({ platform: true });
    const table = await screen.findByTestId("usage-organisations");
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(2);
    expect(cellsOf(rows[0]!)[0]).toBe("8");
    expect(cellsOf(rows[1]!)[0]).toBe("2");
    expect(within(table).getByRole("link", { name: "Harbour Labs" })).toHaveAttribute("href", "/admin/usage?scope=platform&org=harbour-labs");
    expect(screen.getByText(/^No total:/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Download CSV" })).toHaveAttribute("href", expect.stringMatching(/\/platform\/usage\.csv\?months=12$/));
    expect(api.orgUsage).not.toHaveBeenCalled();

    fireEvent.change(screen.getByRole("combobox", { name: "Month" }), { target: { value: "2026-11" } });
    const [first, second] = within(screen.getByTestId("usage-organisations")).getAllByRole("row").slice(1);
    expect(cellsOf(first!)[0]).toBe("14");
    expect(cellsOf(second!)).toEqual(["The organisation did not exist yet."]);
  });

  it("opens one organisation, and says when the address names none", async () => {
    const { unmount } = show({ platform: true, organisation: "harbour-labs" });
    expect(await screen.findByRole("heading", { name: "Harbour Labs" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to every organisation" })).toHaveAttribute("href", "/admin/usage?scope=platform");
    // The platform's file holds every organisation: it is not offered as this one's.
    expect(screen.queryByRole("link", { name: "Download CSV" })).toBeNull();
    unmount();
    show({ platform: true, organisation: "nowhere" });
    expect(await screen.findByText("No such organisation.")).toBeInTheDocument();
  });

  it("refuses anyone else", async () => {
    vi.mocked(api.platformIdentity).mockRejectedValue(forbidden());
    vi.mocked(api.platformUsage).mockRejectedValue(forbidden());
    show({ platform: true });
    expect(await screen.findByText(en["admin.platform.onlyPlatformAdmin"])).toBeInTheDocument();
    expect(screen.queryByTestId("usage-organisations")).toBeNull();
  });
});

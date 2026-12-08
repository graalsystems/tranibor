import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense, act } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import FindingsPage from "@/app/p/[slug]/findings/page";
import { api } from "@/lib/api";
import { findingTypeLabel } from "@/lib/finding-type";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  usePathname: () => "/p/warranty/findings",
}));

/** A workflow's own finding types (ADR 0217): the console shows the title the workflow declares. */
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, findings: vi.fn(), findingAction: vi.fn() } };
});

const base = {
  project_slug: "warranty",
  severity: "high",
  evidence: "claims/2026-03-1187",
  status: "pending",
  occurrences: 1,
  created_at: "2026-11-24T10:00:00Z",
};

describe("a finding's type label", () => {
  it("is the workflow's title when it declares one, else the name", () => {
    expect(findingTypeLabel({ type: "duplicate-claim", type_title: "Suspected duplicate claim" })).toBe(
      "Suspected duplicate claim",
    );
    expect(findingTypeLabel({ type: "security", type_title: null })).toBe("security");
    expect(findingTypeLabel({ type: "docs" })).toBe("docs");
    expect(findingTypeLabel({ type: "ux", type_title: "  " })).toBe("ux");
  });
});

describe("the findings page", () => {
  beforeEach(() => {
    vi.mocked(api.findings).mockResolvedValue({
      items: [
        { ...base, id: "f1", title: "Serial 4471 was claimed in March", type: "duplicate-claim", type_title: "Suspected duplicate claim" },
        { ...base, id: "f2", title: "Password in a fixture", type: "security", type_title: null },
      ],
      meta: { has_more: false },
    } as never);
  });

  it("shows the declared title of a workflow's type and the name of a core one", async () => {
    await act(async () => {
      render(
        <QueryClientProvider client={new QueryClient()}>
          <Suspense fallback={null}>
            <FindingsPage params={Promise.resolve({ slug: "warranty" })} />
          </Suspense>
        </QueryClientProvider>,
      );
    });
    const title = await waitFor(() => screen.getByText("Suspected duplicate claim"));
    expect(title.getAttribute("title")).toBe("duplicate-claim");
    expect(screen.getByText("security")).toBeTruthy();
    expect(screen.queryByText("duplicate-claim")).toBeNull();
  });
});

describe("an imported finding (ADR 0216)", () => {
  it("carries the badge, and a live one does not", async () => {
    vi.mocked(api.findings).mockResolvedValue({
      items: [
        { ...base, id: "f3", title: "Imported one", type: "security", imported: true },
        { ...base, id: "f4", title: "Live one", type: "security" },
      ],
      meta: { has_more: false },
    } as never);
    await act(async () => {
      render(
        <QueryClientProvider client={new QueryClient()}>
          <Suspense fallback={null}>
            <FindingsPage params={Promise.resolve({ slug: "warranty" })} />
          </Suspense>
        </QueryClientProvider>,
      );
    });
    const imported = await waitFor(() => screen.getByText("Imported one"));
    expect(imported.closest("td")).toHaveTextContent("Imported");
    expect(screen.getByText("Live one").closest("td")).not.toHaveTextContent("Imported");
    expect(screen.getAllByTestId("imported-badge")).toHaveLength(1);
  });
});

/** The findings are the console's table (rule A, ADR 0265, OR-1204A-project-findings). */
describe("the findings table", () => {
  function page() {
    return render(
      <QueryClientProvider client={new QueryClient()}>
        <Suspense fallback={null}>
          <FindingsPage params={Promise.resolve({ slug: "warranty" })} />
        </Suspense>
      </QueryClientProvider>,
    );
  }

  it("reads every page of findings, searches them and sorts severity by weight", async () => {
    vi.mocked(api.findings).mockReset();
    vi.mocked(api.findings)
      .mockResolvedValueOnce({
        items: [
          { ...base, id: "a", title: "Low one", type: "docs", severity: "low" },
          { ...base, id: "b", title: "Critical one", type: "security", severity: "critical" },
        ],
        meta: { has_more: true, next_cursor: "c1" },
      } as never)
      .mockResolvedValueOnce({
        items: [{ ...base, id: "c", title: "Medium one", type: "ux", severity: "medium" }],
        meta: { has_more: false },
      } as never);
    await act(async () => {
      page();
    });
    await screen.findByText("Medium one");
    expect(vi.mocked(api.findings).mock.calls[1]?.[1]).toMatchObject({ cursor: "c1" });
    fireEvent.click(screen.getByRole("button", { name: "Severity" }));
    fireEvent.click(screen.getByRole("button", { name: /Severity/ }));
    const rows = within(screen.getAllByRole("rowgroup")[1]!).getAllByRole("row");
    expect(rows.map((r) => r.textContent)).toEqual([
      expect.stringContaining("Critical one"),
      expect.stringContaining("Medium one"),
      expect.stringContaining("Low one"),
    ]);
    fireEvent.change(screen.getByLabelText("Search"), { target: { value: "ux" } });
    expect(screen.queryByText("Low one")).toBeNull();
    expect(screen.getByText("Medium one")).toBeTruthy();
  });

  it("dismisses the ticked findings once confirmed and names a refusal", async () => {
    vi.mocked(api.findings).mockReset();
    vi.mocked(api.findings).mockResolvedValue({
      items: [
        { ...base, id: "f1", title: "First", type: "security" },
        { ...base, id: "f2", title: "Second", type: "security" },
        { ...base, id: "f3", title: "Third", type: "security", status: "dismissed" },
      ],
      meta: { has_more: false },
    } as never);
    vi.mocked(api.findingAction).mockReset();
    vi.mocked(api.findingAction)
      .mockResolvedValueOnce({} as never)
      .mockRejectedValueOnce(new Error("triage needs the developer role"));
    await act(async () => {
      page();
    });
    await screen.findByText("First");
    const tick = (title: string) =>
      fireEvent.click(
        within(screen.getByText(title).closest("tr")!).getByRole("checkbox"),
      );
    tick("Third");
    expect(screen.getByRole("button", { name: "Dismiss" })).toBeDisabled();
    tick("Third");
    tick("First");
    tick("Second");
    fireEvent.click(screen.getByRole("button", { name: "Create the tickets" }));
    expect(screen.getByText(/Create a ticket in the tracker for each of these 2/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(api.findingAction).not.toHaveBeenCalled();
    expect(screen.getByText(/Dismiss these 2 finding\(s\)\? They are recorded as not relevant: First, Second/)).toBeTruthy();
    fireEvent.click(within(screen.getByTestId("confirmation")).getByRole("button", { name: "Dismiss" }));
    await waitFor(() => expect(api.findingAction).toHaveBeenCalledTimes(2));
    expect(vi.mocked(api.findingAction).mock.calls.map((c) => c.join(":"))).toEqual([
      "f1:dismiss",
      "f2:dismiss",
    ]);
    const outcome = await screen.findByTestId("findings-outcome");
    expect(outcome).toHaveTextContent("Done for 1.");
    expect(outcome).toHaveTextContent("Second: triage needs the developer role");
  });

  it("names a finding's origin and the ticket it created", async () => {
    vi.mocked(api.findings).mockReset();
    vi.mocked(api.findings).mockResolvedValue({
      items: [
        {
          ...base,
          id: "f1",
          title: "Linked",
          type: "security",
          status: "created",
          origin_work_item_key: "acme/war#1",
          created_work_item_key: "acme/war#7",
        },
      ],
      meta: { has_more: false },
    } as never);
    await act(async () => {
      page();
    });
    const row = (await screen.findByText("Linked")).closest("tr")!;
    expect(row).toHaveTextContent("Ticket created→ acme/war#7");
    expect(row).toHaveTextContent("acme/war#1");
  });
});

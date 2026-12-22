import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import KnowledgeBasePage from "@/app/knowledge/[slug]/page";
import KnowledgePage from "@/app/knowledge/page";
import NewKnowledgeBasePage from "@/app/knowledge/new/page";
import { api } from "@/lib/api";
import { searchQuality, scopeLabel, statusSummary, stillConverting } from "@/lib/knowledge";
import { documentsServer } from "./page";
import type { KnowledgeBase } from "@/lib/types";
import { pick } from "./pick";

vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind" }) }));
const push = vi.hoisted(() => vi.fn());
// A base's page is in tabs (OR-1222-knowledge-page): these tests read its Documents tab.
const query = vi.hoisted(() => ({ current: new URLSearchParams("tab=documents") }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace: vi.fn() }),
  usePathname: () => "/knowledge",
  useSearchParams: () => query.current,
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      knowledgeBases: vi.fn(),
      updateKnowledgeBase: vi.fn(),
      syncKnowledgeBase: vi.fn(),
      projects: vi.fn(), allProjects: vi.fn(),
      knowledgeBase: vi.fn(),
      knowledgeDocuments: vi.fn(),
      createKnowledgeBase: vi.fn(),
      uploadKnowledgeDocument: vi.fn(),
      knowledgeDocument: vi.fn(),
      convertKnowledgeDocument: vi.fn(),
    },
  };
});

const base: KnowledgeBase = {
  slug: "architecture",
  name: "Architecture framework",
  scope: "projects",
  projects: ["billing-api"],
  groups: [],
  serving_mode: "files",
  status: "active",
  document_count: 2,
  documents_by_status: { ready: 1, failed: 1 },
  documents: [
    { id: "d1", filename: "zoning.pptx", title: "Network zoning principles", mime: "x", size_bytes: 29000, digest: "sha256:a", source: "upload", status: "ready" },
    { id: "d2", filename: "scan.pdf", title: "scan.pdf", mime: "application/pdf", size_bytes: 4000, digest: "sha256:b", source: "upload", status: "failed", error: "the document holds no text" },
  ],
};

function wrap(node: React.ReactNode) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Suspense fallback="…">{node}</Suspense>
    </QueryClientProvider>,
  );
}

describe("what the knowledge pages say", () => {
  it("a scope in words, documents by status, and whether a conversion still runs", () => {
    expect(scopeLabel({ scope: "org", projects: [], groups: [] })).toBe("whole organisation");
    expect(scopeLabel({ scope: "groups", projects: [], groups: ["auditors"] })).toBe("groups: auditors");
    expect(statusSummary({ failed: 1, ready: 3 })).toBe("3 ready · 1 failed");
    expect(statusSummary({ ready: 3, index_failed: 2 })).toBe("3 ready · 2 not indexed");
    expect(statusSummary({})).toBe("no document");
    expect(stillConverting({ documents_by_status: { ready: 2 } })).toBe(false);
    expect(stillConverting({ documents_by_status: { converting: 1 } })).toBe(true);
  });
});

describe("the knowledge page (S33-01)", () => {
  beforeEach(() => {
    push.mockClear();
    vi.mocked(api.projects).mockResolvedValue({
      items: [
        { slug: "billing-api", name: "Billing API" },
        { slug: "checkout-web", name: "Checkout web" },
      ],
    } as never);
  });

  it("lists the bases with their scope and documents, and Create opens a page of its own", async () => {
    vi.mocked(api.knowledgeBases).mockResolvedValue([{ ...base, documents: null }]);
    wrap(<KnowledgePage />);
    const table = await screen.findByTestId("knowledge-bases");
    expect(await within(table).findByText("Architecture framework")).toBeInTheDocument();
    expect(table).toHaveTextContent("Billing API");
    expect(within(table).getByRole("link", { name: "Billing API" })).toHaveAttribute("href", "/p/billing-api/knowledge");
    expect(table).toHaveTextContent("1 ready · 1 failed");
    expect(screen.getByRole("link", { name: "Create" })).toHaveAttribute("href", "/knowledge/new");
    // No creation form folds into the list any more (ADR 0265 §4).
    expect(screen.queryByPlaceholderText("architecture-framework")).toBeNull();
  });

  it("says each base's health and search quality, worst first, and keeps the ones that need a person (S88-23)", async () => {
    const row = (slug: string, extra: Partial<KnowledgeBase>): KnowledgeBase => ({
      ...base,
      slug,
      name: slug,
      documents: null,
      sources: null,
      documents_by_status: { ready: 10 },
      eval_set: [],
      eval_result: null,
      ...extra,
    });
    const asked = [{ question: "q", expected: ["a.md"] }];
    vi.mocked(api.knowledgeBases).mockResolvedValue([
      row("calm", { eval_set: asked, eval_result: { recall: 0.9 } }),
      row("broken", { documents_by_status: { ready: 10, failed: 4, index_failed: 1 } }),
      row("cut-off", { sources_failing: 1, sources_overdue: 2 }),
      row("disputed", { conflicts_open: 3 }),
      row("blind", { eval_set: asked, eval_result: { recall: 0 } }),
      row("gone", { status: "archived" }),
      row("bare", { documents_by_status: {} }),
    ]);
    wrap(<KnowledgePage />);
    const health = async (slug: string) => (await screen.findByTestId(`health-of-${slug}`)).textContent;
    expect(await health("calm")).toBe("Ready");
    expect(await health("broken")).toBe("Needs attention5 documents failed");
    expect(await health("cut-off")).toBe("Needs attention1 source failing · 2 sources late");
    expect(await health("disputed")).toBe("To settle3 conflicts");
    expect(await health("gone")).toBe("Archived");
    expect(await health("bare")).toBe("Empty");
    // Ready, and yet its search finds nothing: the second measure is what says so.
    expect(await health("blind")).toBe("Ready");
    expect(screen.getByTestId("quality-of-blind")).toHaveTextContent("0 %");
    expect(screen.getByTestId("quality-of-calm")).toHaveTextContent("90 %");
    expect(screen.getByTestId("quality-of-broken")).toHaveTextContent("not measured");
    fireEvent.click(screen.getByRole("button", { name: "Health" }));
    const order = screen.getAllByTestId(/^health-of-/).map((cell) => cell.dataset.testid);
    expect(order.slice(0, 3).sort()).toEqual(["health-of-broken", "health-of-cut-off", "health-of-disputed"]);
    expect(order[2]).toBe("health-of-disputed");
    expect(order.at(-1)).toBe("health-of-gone");
    fireEvent.click(screen.getByRole("button", { name: "Needs attention (3)" }));
    expect(screen.getAllByTestId(/^health-of-/)).toHaveLength(3);
    expect(window.location.search).toBe("?health=attention");
    fireEvent.click(screen.getByRole("button", { name: "Needs attention (3)" }));
    expect(screen.getAllByTestId(/^health-of-/)).toHaveLength(7);
    expect(window.location.search).toBe("");
  });

  it("a base serving many projects links three at most, then to its own page for the rest", async () => {
    vi.mocked(api.knowledgeBases).mockResolvedValue([{ ...base, documents: null, projects: ["alpha", "bravo", "charlie", "delta", "echo"] }]);
    wrap(<KnowledgePage />);
    const used = await screen.findByTestId(`used-by-${base.slug}`);
    expect(within(used).getAllByRole("link").map((link) => link.textContent)).toEqual(["alpha", "bravo", "and 3 more"]);
    expect(within(used).getByRole("link", { name: "and 3 more" })).toHaveAttribute("href", `/knowledge/${base.slug}`);
  });

  it("a base shows each document's status, the reason of a failure, and its markdown", async () => {
    vi.mocked(api.knowledgeBase).mockResolvedValue(base);
    vi.mocked(api.knowledgeDocuments).mockImplementation(documentsServer(base.documents!));
    vi.mocked(api.knowledgeDocument).mockResolvedValue({ ...base.documents![0]!, markdown: "# Network zoning principles\n" });
    await act(async () => {
      wrap(<KnowledgeBasePage params={Promise.resolve({ slug: "architecture" })} />);
    });
    const documents = await screen.findByTestId("knowledge-documents");
    expect(documents).toHaveTextContent("Ready");
    expect(documents).toHaveTextContent("the document holds no text");
    expect(screen.getAllByRole("button", { name: "Convert again" })).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Network zoning principles" }));
    expect(await screen.findByTestId("knowledge-markdown")).toHaveTextContent("# Network zoning principles");
  });

  it("says which sheets of a ready document were cut, in the list and where it is read (S42-09e)", async () => {
    const cut = { ...base.documents![0]!, warnings: ['Sheet "Q3": 1200 more rows not shown (the first 2000 are kept)'] };
    vi.mocked(api.knowledgeBase).mockResolvedValue({ ...base, documents: [cut] });
    vi.mocked(api.knowledgeDocuments).mockImplementation(documentsServer([cut]));
    vi.mocked(api.knowledgeDocument).mockResolvedValue({ ...cut, markdown: "## Q3\n" });
    await act(async () => {
      wrap(<KnowledgeBasePage params={Promise.resolve({ slug: "architecture" })} />);
    });
    expect(await screen.findByTestId(`document-warnings-${cut.id}`)).toHaveTextContent('Cut: Sheet "Q3": 1200 more rows not shown');
    fireEvent.click(screen.getByRole("button", { name: cut.title }));
    expect(await screen.findByTestId("knowledge-document-warning")).toHaveTextContent("1200 more rows not shown");
  });

  it("uploads each chosen file", async () => {
    vi.mocked(api.knowledgeBase).mockResolvedValue({ ...base, documents: [] });
    vi.mocked(api.uploadKnowledgeDocument).mockResolvedValue({ ...base.documents![0]!, status: "pending" });
    await act(async () => {
      wrap(<KnowledgeBasePage params={Promise.resolve({ slug: "architecture" })} />);
    });
    const input = await screen.findByLabelText("Documents to upload");
    const deck = new File(["x"], "zoning.pptx");
    fireEvent.change(input, { target: { files: [deck] } });
    await waitFor(() => expect(api.uploadKnowledgeDocument).toHaveBeenCalledWith("northwind", "architecture", deck));
    expect(await screen.findByRole("status")).toHaveTextContent("zoning.pptx: pending");
  });
});

describe("the registry's scope (S39-14)", () => {
  const org: KnowledgeBase = { ...base, slug: "policy", name: "Security policy", scope: "org", projects: [] };
  const people: KnowledgeBase = { ...base, slug: "audit", name: "Audit notes", scope: "groups", projects: [], groups: ["auditors"] };
  beforeEach(() => {
    vi.mocked(api.projects).mockResolvedValue({
      items: [
        { slug: "billing-api", name: "Billing API" },
        { slug: "checkout-web", name: "Checkout web" },
      ],
    } as never);
    vi.mocked(api.allProjects).mockResolvedValue([
      { slug: "billing-api", name: "Billing API" },
      { slug: "checkout-web", name: "Checkout web" },
    ] as never);
    vi.mocked(api.knowledgeBases).mockResolvedValue([org, base, people].map((b) => ({ ...b, documents: null })));
    vi.mocked(api.createKnowledgeBase).mockResolvedValue(base);
    window.history.replaceState(null, "", "/knowledge");
  });

  it("filters by scope and says who uses each base", async () => {
    wrap(<KnowledgePage />);
    const table = await screen.findByTestId("knowledge-bases");
    await waitFor(() => expect(table).toHaveTextContent("Every project"));
    expect(table).toHaveTextContent("People in groups auditors (never agents)");
    fireEvent.click(screen.getByRole("button", { name: "Group" }));
    await waitFor(() => expect(table).not.toHaveTextContent("Security policy"));
    expect(table).toHaveTextContent("Audit notes");
    expect(window.location.search).toBe("?scope=groups");
    fireEvent.click(screen.getByRole("button", { name: "All" }));
    await waitFor(() => expect(table).toHaveTextContent("Security policy"));
  });

  it("picks the projects from a list, not from typed slugs, and opens the base it created", async () => {
    push.mockClear();
    wrap(<NewKnowledgeBasePage />);
    fireEvent.change(screen.getByRole("combobox", { name: "Scope" }), { target: { value: "projects" } });
    expect(screen.queryByText(/comma-separated/)).toBeNull();
    await pick(screen.getByLabelText("Projects served"), "checkout-web");
    fireEvent.change(screen.getByPlaceholderText("architecture-framework"), { target: { value: "checkout-docs" } });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    await waitFor(() => expect(api.createKnowledgeBase).toHaveBeenCalled());
    expect(vi.mocked(api.createKnowledgeBase).mock.calls[0]![1]).toMatchObject({ scope: "projects", projects: ["checkout-web"] });
    expect(screen.getByText(/create it from the project's Knowledge page/)).toBeInTheDocument();
    await waitFor(() => expect(push).toHaveBeenCalledWith("/knowledge/architecture"));
  });
});

describe("the knowledge base creation page (OR-1204-24)", () => {
  beforeEach(() => {
    push.mockClear();
    vi.mocked(api.createKnowledgeBase).mockReset();
    vi.mocked(api.projects).mockResolvedValue({ items: [] } as never);
    vi.mocked(api.allProjects).mockResolvedValue([] as never);
  });

  it("creates an organisation-wide base with its description and opens it", async () => {
    vi.mocked(api.createKnowledgeBase).mockResolvedValue({ ...base, slug: "security" });
    wrap(<NewKnowledgeBasePage />);
    fireEvent.change(screen.getByPlaceholderText("architecture-framework"), { target: { value: "security" } });
    fireEvent.change(screen.getByLabelText("Description"), { target: { value: "  The security policy  " } });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    await waitFor(() => expect(api.createKnowledgeBase).toHaveBeenCalled());
    expect(vi.mocked(api.createKnowledgeBase).mock.calls[0]).toEqual([
      "northwind",
      { slug: "security", name: "security", description: "The security policy", scope: "org", serving_mode: "files", projects: [], groups: [] },
    ]);
    await waitFor(() => expect(push).toHaveBeenCalledWith("/knowledge/security"));
    expect(screen.getByRole("link", { name: "Cancel" })).toHaveAttribute("href", "/knowledge");
  });

  it("refuses the slug the creation page itself uses, and says the server's refusal", async () => {
    wrap(<NewKnowledgeBasePage />);
    fireEvent.change(screen.getByPlaceholderText("architecture-framework"), { target: { value: "new" } });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    expect(await screen.findByText(/`new` is reserved/)).toBeInTheDocument();
    expect(api.createKnowledgeBase).not.toHaveBeenCalled();

    vi.mocked(api.createKnowledgeBase).mockRejectedValue(new Error("knowledge base `cos` already exists"));
    fireEvent.change(screen.getByPlaceholderText("architecture-framework"), { target: { value: "cos" } });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    expect(await screen.findByText("knowledge base `cos` already exists")).toBeInTheDocument();
    expect(push).not.toHaveBeenCalled();
  });
});

describe("the knowledge list is the console's table (OR-1204-24, ADR 0265)", () => {
  const archived: KnowledgeBase = { ...base, slug: "old-policy", name: "Old policy", scope: "org", projects: [], status: "archived" };
  const many: KnowledgeBase[] = Array.from({ length: 30 }, (_, n) => ({
    ...base,
    slug: `base-${String(n).padStart(2, "0")}`,
    name: `Base ${String(n).padStart(2, "0")}`,
    scope: "org",
    projects: [],
    documents: null,
    created_at: "2026-11-08T22:04:18Z",
    updated_at: "2026-11-08T22:04:33Z",
  }));
  beforeEach(() => {
    push.mockClear();
    vi.mocked(api.projects).mockResolvedValue({ items: [] } as never);
    vi.mocked(api.allProjects).mockResolvedValue([] as never);
    vi.mocked(api.updateKnowledgeBase).mockReset();
    vi.mocked(api.syncKnowledgeBase).mockReset();
    window.history.replaceState(null, "", "/knowledge");
  });

  it("pages 25 rows, searches every base loaded, and a row opens its base", async () => {
    vi.mocked(api.knowledgeBases).mockResolvedValue(many);
    wrap(<KnowledgePage />);
    const table = await screen.findByTestId("knowledge-bases");
    await waitFor(() => expect(table).toHaveTextContent("1–25 of 30"));
    expect(table).not.toHaveTextContent("Base 29");
    fireEvent.change(screen.getByPlaceholderText(/Search by name/), { target: { value: "base-29" } });
    expect(table).toHaveTextContent("1–1 of 1");
    expect(within(table).getByRole("link", { name: /Base 29/ })).toHaveAttribute("href", "/knowledge/base-29");
    fireEvent.click(within(table).getByText(/^\d{2}\/\d{2}\/\d{2,4}/));
    expect(push).toHaveBeenCalledWith("/knowledge/base-29");
  });

  it("shows each base's sources count and last sync, never when none synced, both sortable", async () => {
    const synced = new Date(Date.now() - 3 * 3_600_000).toISOString();
    const older = new Date(Date.now() - 2 * 86_400_000).toISOString();
    vi.mocked(api.knowledgeBases).mockResolvedValue([
      { ...many[0]!, sources_count: 2, last_synced_at: synced },
      { ...many[1]!, sources_count: 0, last_synced_at: null },
      { ...many[2]!, sources_count: 5, last_synced_at: older },
    ]);
    wrap(<KnowledgePage />);
    const table = await screen.findByTestId("knowledge-bases");
    await waitFor(() => expect(table).toHaveTextContent("Base 02"));
    const header = within(table).getAllByRole("columnheader").map((cell) => cell.textContent);
    expect(header).toEqual(expect.arrayContaining(["Sources", "Last sync"]));
    const row = (name: string) => within(table).getByRole("link", { name: new RegExp(name) }).closest("tr")!;
    expect(row("Base 00")).toHaveTextContent("3 hours ago");
    expect(within(row("Base 00")).getByText("3 hours ago")).toHaveAttribute("title", expect.stringMatching(/\d/));
    expect(row("Base 01")).toHaveTextContent("never");
    expect(row("Base 02")).toHaveTextContent("2 days ago");
    const order = () =>
      within(table)
        .getAllByRole("link")
        .map((link) => link.textContent?.match(/Base \d{2}/)?.[0])
        .filter(Boolean);
    fireEvent.click(within(table).getByRole("button", { name: "Sources" }));
    expect(order()).toEqual(["Base 01", "Base 00", "Base 02"]);
    fireEvent.click(within(table).getByRole("button", { name: "Last sync" }));
    // oldest first; a base never synced goes last
    expect(order()).toEqual(["Base 02", "Base 00", "Base 01"]);
  });

  it("syncs the ticked bases and says which one the server refused", async () => {
    vi.mocked(api.knowledgeBases).mockResolvedValue(many.slice(0, 3));
    vi.mocked(api.syncKnowledgeBase).mockImplementation(async (_org, slug) => {
      if (slug === "base-01") throw new Error("you cannot edit this base");
      return base;
    });
    wrap(<KnowledgePage />);
    const table = await screen.findByTestId("knowledge-bases");
    const sync = await within(table).findByRole("button", { name: "Sync now" });
    expect(sync).toBeDisabled();
    const ticks = within(table).getAllByRole("checkbox", { name: "Select this row" });
    fireEvent.click(ticks[0]!);
    fireEvent.click(ticks[1]!);
    fireEvent.click(sync);
    await waitFor(() => expect(api.syncKnowledgeBase).toHaveBeenCalledTimes(2));
    expect(vi.mocked(api.syncKnowledgeBase).mock.calls.map((call) => call[1])).toEqual(["base-00", "base-01"]);
    const outcome = await screen.findByTestId("knowledge-bulk-outcome");
    expect(outcome).toHaveTextContent("Done for 1 knowledge base(s).");
    expect(outcome).toHaveTextContent("base-01: you cannot edit this base");
  });

  it("archives only after a confirmation, and restores an archived base", async () => {
    vi.mocked(api.knowledgeBases).mockResolvedValue([{ ...base, documents: null }, archived]);
    vi.mocked(api.updateKnowledgeBase).mockResolvedValue(base);
    wrap(<KnowledgePage />);
    const table = await screen.findByTestId("knowledge-bases");
    await waitFor(() => expect(table).toHaveTextContent("Archived"));
    const [first, second] = within(table).getAllByRole("checkbox", { name: "Select this row" });
    // Sorted by name: Architecture framework, then Old policy.
    fireEvent.click(first!);
    expect(within(table).getByRole("button", { name: "Restore" })).toBeDisabled();
    fireEvent.click(within(table).getByRole("button", { name: "Archive" }));
    expect(api.updateKnowledgeBase).not.toHaveBeenCalled();
    expect(await within(table).findByText(/Archive 1 knowledge base\(s\) \(architecture\)/)).toBeInTheDocument();
    // The confirmation sits above the table: its button comes first.
    const confirm = within(table).getAllByRole("button", { name: "Archive" })[0]!;
    fireEvent.click(confirm);
    await waitFor(() =>
      expect(api.updateKnowledgeBase).toHaveBeenCalledWith("northwind", "architecture", { status: "archived" }),
    );

    vi.mocked(api.updateKnowledgeBase).mockClear();
    fireEvent.click(second!);
    expect(within(table).getByRole("button", { name: "Archive" })).toBeDisabled();
    fireEvent.click(within(table).getByRole("button", { name: "Restore" }));
    await waitFor(() =>
      expect(api.updateKnowledgeBase).toHaveBeenCalledWith("northwind", "old-policy", { status: "active" }),
    );
  });

  it("a base the caller may not archive cannot be ticked into Archive", async () => {
    const readOnly = { ...base, documents: null, can: { edit: false, distill: false, share: false, archive: false, widen: false } };
    vi.mocked(api.knowledgeBases).mockResolvedValue([readOnly]);
    wrap(<KnowledgePage />);
    const table = await screen.findByTestId("knowledge-bases");
    fireEvent.click(await within(table).findByRole("checkbox", { name: "Select this row" }));
    expect(within(table).getByRole("button", { name: "Archive" })).toBeDisabled();
    expect(within(table).getByRole("button", { name: "Sync now" })).toBeDisabled();
  });
});

describe("an eval that searched an empty index is no score (S88-32)", () => {
  const asked = [{ question: "q", expected: ["a.md"] }];
  const ran = { ran_at: "2026-12-18T18:56:28Z", recall: 0, mode: "hybrid" };
  const quality = (eval_result: object) => searchQuality({ eval_set: asked, eval_result } as never);

  it("says so instead of a red 0 %, whether the run counted its passages or not", () => {
    for (const result of [
      { ...ran, passages: 0 },
      { ...ran, cases: [{ returned: [] }] },
    ]) {
      expect(quality(result)).toMatchObject({ label: "not measured", recall: null });
      expect(quality(result).title).toMatch(/run it again/);
      expect(quality(result).tone).toBeUndefined();
    }
  });

  it("keeps the 0 % of a full index", () => {
    expect(quality({ ...ran, passages: 4, cases: [{ returned: [] }] })).toMatchObject({ tone: "danger", recall: 0 });
    expect(quality({ ...ran, cases: [{ returned: ["b.md"] }] })).toMatchObject({ tone: "danger", recall: 0 });
  });
});
